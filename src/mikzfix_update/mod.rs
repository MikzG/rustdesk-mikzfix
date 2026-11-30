//! mikzfix: automatic updates from mikzfix.tech (network, state and platform glue).
//!
//! Flow: the window (every platform) checks the production manifest at start and every ~12 h
//! and shows a card ("Atualização disponível"). The installed service (Windows MSI install,
//! macOS LaunchDaemon) checks on the same schedule and, when there is no session, downloads the
//! file named in the manifest, checks its size and sha256, and installs it silently:
//! Windows `msiexec /i ... /qn` (no MIKZFIX_* properties, so the customer's choices stay),
//! macOS the existing silent DMG path. Linux and Android only show the card with the link to
//! the site. Rules (all in `manifesto.rs`, unit-tested): https to mikzfix.tech only, never a
//! downgrade, never from a local build (build 0), sha256 must match before anything runs.

pub mod manifesto;

pub use manifesto::*;

use hbb_common::{anyhow::anyhow, config, log, ResultType};
use std::{
    sync::{Mutex, Once},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

lazy_static::lazy_static! {
    /// Newest version seen by the window's own check (and its notes).
    static ref NOVA: Mutex<Option<(Versao, Notas)>> = Mutex::new(None);
}

static INICIO_JANELA: Once = Once::new();

/// The version this binary is: `crate::VERSION` plus the CI build number.
pub fn versao_atual() -> Versao {
    let base = Versao::parse(crate::VERSION).unwrap_or(Versao {
        major: 0,
        minor: 0,
        patch: 0,
        build: 0,
    });
    base.com_build(numero_build(option_env!("MIKZFIX_BUILD")))
}

/// `1.4.9-mf42` (shown in About and sent as the User-Agent).
pub fn versao_texto() -> String {
    versao_atual().to_string()
}

pub fn semente() -> u64 {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0);
    nanos ^ ((std::process::id() as u64) << 32)
}

#[cfg_attr(
    not(any(target_os = "windows", target_os = "macos")),
    allow(dead_code)
)]
fn agora_segs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

pub fn atraso_primeira() -> Duration {
    atraso(PRIMEIRA_BASE_SEGS, PRIMEIRA_VARIACAO_SEGS, semente())
}

pub fn atraso_intervalo() -> Duration {
    atraso(INTERVALO_BASE_SEGS, INTERVALO_VARIACAO_SEGS, semente())
}

pub fn atraso_repetir() -> Duration {
    atraso(REPETIR_BASE_SEGS, REPETIR_VARIACAO_SEGS, semente())
}

/// Automatic updates are on unless the customer turns them off (`allow-auto-update=N`).
/// Called from `load_custom_client()`, so every process (window, service) sees the default.
pub fn ligar_por_omissao() {
    config::DEFAULT_SETTINGS
        .write()
        .unwrap()
        .entry(config::keys::OPTION_ALLOW_AUTO_UPDATE.to_owned())
        .or_insert_with(|| "Y".to_owned());
}

fn user_agent() -> String {
    format!("MikzFixRemote/{}", versao_texto())
}

/// Blocking. Fetches and validates `latest.json` (https, mikzfix.tech only, no redirect away).
pub fn buscar_manifesto() -> ResultType<Manifesto> {
    let client = crate::hbbs_http::create_http_client_with_url_strict(URL_MANIFESTO)?;
    let resp = client
        .get(URL_MANIFESTO)
        .header(reqwest::header::USER_AGENT, user_agent())
        .header(reqwest::header::CACHE_CONTROL, "no-cache")
        .timeout(Duration::from_secs(60))
        .send()?;
    if !resp.status().is_success() {
        return Err(anyhow!(
            "[mikzfix-update] {} respondeu {}",
            URL_MANIFESTO,
            resp.status()
        ));
    }
    if resp.url().as_str() != URL_MANIFESTO {
        return Err(anyhow!(
            "[mikzfix-update] o manifesto foi redirecionado para {}",
            resp.url()
        ));
    }
    let bytes = resp.bytes()?;
    ler_manifesto(&bytes).map_err(|e| anyhow!("[mikzfix-update] {}", e))
}

/// Downloads `f` into `destino` (created new, never reused), checking size and sha256 while
/// writing and again from disk. On error the caller removes `destino`.
#[cfg(any(target_os = "windows", target_os = "macos"))]
pub fn descarregar(f: &Ficheiro, destino: &std::path::Path) -> ResultType<()> {
    url_permitido(&f.url).map_err(|e| anyhow!("[mikzfix-update] {}", e))?;
    let client = crate::hbbs_http::create_http_client_with_url_strict(&f.url)?;
    let mut resp = client
        .get(&f.url)
        .header(reqwest::header::USER_AGENT, user_agent())
        .timeout(Duration::from_secs(30 * 60))
        .send()?;
    if !resp.status().is_success() {
        return Err(anyhow!(
            "[mikzfix-update] download de {} respondeu {}",
            f.url,
            resp.status()
        ));
    }
    if url_permitido(resp.url().as_str()).is_err() {
        return Err(anyhow!(
            "[mikzfix-update] download redirecionado para fora: {}",
            resp.url()
        ));
    }
    let ficheiro = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(destino)?;
    let mut escritor = EscritorComHash::new(ficheiro, f.size);
    std::io::copy(&mut resp, &mut escritor)?;
    let (ficheiro, sha, n) = escritor.terminar();
    ficheiro.sync_all()?;
    drop(ficheiro);
    confirmar(&sha, n, f).map_err(|e| anyhow!("[mikzfix-update] {}", e))?;
    let (sha, n) = sha256_ficheiro(destino)?;
    confirmar(&sha, n, f).map_err(|e| anyhow!("[mikzfix-update] no disco: {}", e))?;
    log::info!(
        "[mikzfix-update] descarregado {} ({} bytes, sha256 confere)",
        f.url,
        n
    );
    Ok(())
}

/// Where the service leaves the "installing" marker for the window. Windows: next to the
/// installed exe (Program Files, not writable by users). macOS: /var/run (root only).
#[cfg(target_os = "windows")]
fn caminho_marcador() -> Option<std::path::PathBuf> {
    std::env::current_exe()
        .ok()?
        .parent()
        .map(|d| d.join("atualizacao.json"))
}

#[cfg(target_os = "macos")]
fn caminho_marcador() -> Option<std::path::PathBuf> {
    Some(std::path::PathBuf::from(
        "/var/run/mikzfix-remote-atualizacao.json",
    ))
}

#[cfg(target_os = "windows")]
pub fn marcar_a_instalar(versao: &Versao) {
    if let Some(p) = caminho_marcador() {
        if let Err(e) = std::fs::write(&p, marcador_json(versao, agora_segs())) {
            log::warn!("[mikzfix-update] marcador {}: {}", p.display(), e);
        }
    }
}

#[cfg(target_os = "macos")]
pub fn marcar_a_instalar(versao: &Versao) {
    use std::io::Write;
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    let Some(p) = caminho_marcador() else {
        return;
    };
    let r = (|| -> std::io::Result<()> {
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o644)
            .custom_flags(hbb_common::libc::O_NOFOLLOW | hbb_common::libc::O_CLOEXEC)
            .open(&p)?;
        let m = f.metadata()?;
        if !m.file_type().is_file() || m.uid() != 0 {
            return Err(std::io::Error::new(
                std::io::ErrorKind::Other,
                "o marcador não é um ficheiro do root",
            ));
        }
        f.write_all(marcador_json(versao, agora_segs()).as_bytes())
    })();
    if let Err(e) = r {
        log::warn!("[mikzfix-update] marcador {}: {}", p.display(), e);
    }
}

#[cfg(any(target_os = "windows", target_os = "macos"))]
pub fn limpar_marcador() {
    if let Some(p) = caminho_marcador() {
        std::fs::remove_file(p).ok();
    }
}

fn versao_a_instalar(atual: Versao) -> Option<Versao> {
    #[cfg(any(target_os = "windows", target_os = "macos"))]
    {
        let bytes = std::fs::read(caminho_marcador()?).ok()?;
        return ler_marcador(&bytes, atual, agora_segs());
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        let _ = atual;
        None
    }
}

/// Whether this machine installs updates by itself (what the card says).
fn instala_sozinha() -> bool {
    if versao_atual().build == 0
        || !config::Config::get_bool_option(config::keys::OPTION_ALLOW_AUTO_UPDATE)
    {
        return false;
    }
    #[cfg(target_os = "windows")]
    return crate::platform::is_installed() && crate::platform::is_msi_installed().unwrap_or(false);
    #[cfg(target_os = "macos")]
    return crate::platform::is_installed() && crate::platform::macos::is_installed_daemon(false);
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    return false;
}

/// JSON for the window (`main_get_common("mikzfix-update")`), see `estado_json`.
pub fn estado_para_janela() -> String {
    let atual = versao_atual();
    let sem_notas = Notas::default();
    if let Some(v) = versao_a_instalar(atual) {
        return estado_json("a-instalar", &atual, Some(&v), true, &sem_notas);
    }
    let nova = NOVA.lock().unwrap().clone();
    match nova {
        Some((v, notas)) if v > atual => {
            estado_json("disponivel", &atual, Some(&v), instala_sozinha(), &notas)
        }
        _ => estado_json("nenhuma", &atual, None, instala_sozinha(), &sem_notas),
    }
}

fn verificar_para_janela() -> ResultType<()> {
    let m = buscar_manifesto()?;
    let atual = versao_atual();
    match avaliar(&m, atual, None) {
        Oferta::Nenhuma => {
            *NOVA.lock().unwrap() = None;
            log::info!("[mikzfix-update] sem versão nova ({} é a atual)", atual);
        }
        Oferta::Nova { versao, .. } => {
            log::info!("[mikzfix-update] versão nova {} (esta é {})", versao, atual);
            *NOVA.lock().unwrap() = Some((versao, m.notas.clone()));
            avisar_janela();
        }
    }
    Ok(())
}

/// The mobile page shows its "new version" bar when `updateUrl` is set; the desktop card
/// reads `estado_para_janela()` instead.
fn avisar_janela() {
    #[cfg(feature = "flutter")]
    {
        let data = serde_json::json!({
            "name": "check_software_update_finish",
            "url": URL_PAGINA,
        })
        .to_string();
        let _ = crate::flutter::push_global_event(crate::flutter::APP_TYPE_MAIN, data);
    }
}

/// The window's own check (start + every ~12 h). Only reads; never installs.
pub fn iniciar_verificacao_janela() {
    INICIO_JANELA.call_once(|| {
        let r = std::thread::Builder::new()
            .name("mikzfix-update-janela".to_owned())
            .spawn(|| {
                let mut espera = atraso(5, 55, semente());
                loop {
                    std::thread::sleep(espera);
                    espera = match verificar_para_janela() {
                        Ok(()) => atraso_intervalo(),
                        Err(e) => {
                            log::warn!("[mikzfix-update] verificação falhou: {}", e);
                            atraso_repetir()
                        }
                    };
                }
            });
        if let Err(e) = r {
            log::error!("[mikzfix-update] não arrancou a verificação: {}", e);
        }
    });
}
