//! Native Bedrock transport for the Assistant. The rest of the app keeps its
//! usual Chat Completions history, tool approval and streaming preview.
use crate::provider::Config;
#[cfg(not(target_arch = "wasm32"))]
use crate::provider::HttpRequest;

#[cfg(not(target_arch = "wasm32"))]
pub(crate) mod reply;
#[cfg(not(target_arch = "wasm32"))]
mod request;
#[cfg(not(target_arch = "wasm32"))]
mod sign;
#[cfg(all(test, not(target_arch = "wasm32")))]
mod tests;

pub(crate) const PRIVACY: &str = "Amazon Web Services (US) runs the models. Prompts and replies aren't used to train them. AWS may retain them for abuse checks depending on model and account settings.";

pub(crate) fn selected(id: &str) -> bool {
    matches!(id, "bedrock" | "bedrock-mantle")
}

pub(crate) fn valid_base(cfg: &Config) -> bool {
    #[cfg(not(target_arch = "wasm32"))]
    {
        request::Endpoint::parse(cfg.base_url.trim()).is_some_and(|ep| ep.mantle == (cfg.provider == "bedrock-mantle"))
    }
    #[cfg(target_arch = "wasm32")]
    {
        let _ = cfg;
        false
    }
}

const SIGV4: &str = "AWS4-HMAC-SHA256";

fn iam_enabled() -> bool {
    matches!(std::env::var("RUSTGIS_BEDROCK_USE_AWS_CREDENTIALS").as_deref(), Ok("true" | "1"))
}

pub(crate) fn missing(cfg: &Config) -> Option<&'static str> {
    if !valid_base(cfg) {
        Some("Enter the regional AWS address for this Bedrock service.")
    } else if cfg.key.trim().is_empty() && !iam_enabled() {
        Some("Enter a Bedrock API key or set RUSTGIS_BEDROCK_USE_AWS_CREDENTIALS=1.")
    } else {
        None
    }
}

pub(crate) fn authenticate(cfg: &Config, headers: &mut Vec<(String, String)>) {
    if !valid_base(cfg) {
        headers.clear();
    } else if cfg.key.trim().is_empty() && iam_enabled() {
        // Only the explicit preset requests AWS credentials. The native
        // worker replaces the scheme with a signature on the final bytes.
        headers.push(("Authorization".into(), SIGV4.into()));
    }
}

#[cfg(not(target_arch = "wasm32"))]
pub(crate) struct Prepared {
    pub http: HttpRequest,
    chat: Option<request::Request>,
}

#[cfg(not(target_arch = "wasm32"))]
impl Prepared {
    pub fn decoder(&self, success: bool) -> Option<reply::Stream> {
        self.chat.as_ref().filter(|r| success && r.stream).map(reply::Stream::new)
    }

    pub fn completion(&self, bytes: Vec<u8>) -> Result<Vec<u8>, String> {
        match &self.chat {
            Some(chat) => reply::completion(chat, &bytes),
            None => Ok(bytes),
        }
    }
}

#[cfg(not(target_arch = "wasm32"))]
pub(crate) fn prepare(req: &HttpRequest) -> Result<Option<Prepared>, String> {
    use request::{Api, Endpoint};
    let suffix = if req.method == "GET" { "/models" } else { "/chat/completions" };
    let Some(ep) = req.url.strip_suffix(suffix).and_then(Endpoint::parse) else {
        return Ok(None);
    };
    let key = match req.headers.iter().find(|(k, _)| k.eq_ignore_ascii_case("authorization")).map(|(_, v)| v.as_str()) {
        Some(SIGV4) if iam_enabled() => None,
        Some(header) => Some(header.strip_prefix("Bearer ").filter(|k| !k.is_empty()).ok_or("Invalid Bedrock authentication.")?),
        None => return Err("A Bedrock key or AWS credentials are required.".into()),
    };
    let chat = req.body.as_deref().map(|body| ep.prepare(serde_json::from_str(body).map_err(|e| e.to_string())?)).transpose()?;
    let url = chat.as_ref().map_or_else(|| ep.models_url(), |r| r.url.clone());
    let api = chat.as_ref().map_or(Api::Chat, |r| r.api);
    let body = chat.as_ref().map(|r| r.body.to_string());
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|e| e.to_string())?;
    let mut headers = rt.block_on(ep.headers(api, &url, body.as_deref(), key))?;
    if chat.as_ref().is_some_and(|r| r.stream) {
        let accept = if matches!(api, Api::Invoke | Api::Converse) { "application/vnd.amazon.eventstream" } else { "text/event-stream" };
        headers.push(("Accept".into(), accept.into()));
    }
    Ok(Some(Prepared { http: HttpRequest { method: req.method, url, headers, body }, chat }))
}
