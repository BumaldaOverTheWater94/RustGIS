//! Join the two regional control-plane catalogs on foundation model ID.
//! A text-output foundation model may require a profile for every invocation.
use crate::{Error, HttpRequest, HttpResponse};
use serde_json::{Value, json};
use std::collections::HashSet;

fn origin(req: &HttpRequest) -> Option<&str> {
    let origin = req.url.strip_suffix(super::FOUNDATION)?;
    super::region(origin.strip_prefix("https://")?, "catalog")?;
    (req.method == "GET").then_some(origin)
}

fn includes(values: &Value, name: &str) -> bool {
    values.as_array().is_some_and(|items| items.iter().any(|v| v == name))
}

/// Keep the same validated host and authentication mode on every page. The
/// native worker signs each new URL separately within the original deadline.
pub(crate) fn merge(
    req: &HttpRequest,
    mut response: HttpResponse,
    mut fetch: impl FnMut(&HttpRequest) -> Result<HttpResponse, Error>,
) -> Result<HttpResponse, Error> {
    let Some(origin) = origin(req) else { return Ok(response) };
    if response.status != 200 {
        return Ok(response);
    }
    let data: Value = serde_json::from_slice(&response.body).map_err(|_| "Invalid Bedrock model catalog.")?;
    let mut active = HashSet::new();
    let mut ids = HashSet::new();
    for model in data["modelSummaries"].as_array().ok_or("Missing Bedrock models.")? {
        if model["modelLifecycle"]["status"] != "ACTIVE"
            || !includes(&model["inputModalities"], "TEXT")
            || !includes(&model["outputModalities"], "TEXT")
        {
            continue;
        }
        if let Some(id) = model["modelId"].as_str() {
            active.insert(id);
            if includes(&model["inferenceTypesSupported"], "ON_DEMAND") {
                ids.insert(id.to_owned());
            }
        }
    }

    // Profile discovery is optional. Keep direct IDs and previously completed
    // pages if the next page fails, and let the caller show a partial-list notice.
    let complete = profiles(req, origin, &active, &mut ids, &mut fetch).is_some();
    let models: Vec<_> = ids.into_iter().map(|id| json!({"id":id})).collect();
    response.body = json!({"data":models,"profilesIncomplete":!complete}).to_string().into_bytes();
    Ok(response)
}

pub(super) const MAX_PAGES: usize = 100;

fn profiles(
    req: &HttpRequest,
    origin: &str,
    active: &HashSet<&str>,
    ids: &mut HashSet<String>,
    fetch: &mut impl FnMut(&HttpRequest) -> Result<HttpResponse, Error>,
) -> Option<()> {
    let first = format!("{origin}/inference-profiles?maxResults=1000");
    let mut page = HttpRequest { url: first.clone(), ..req.clone() };
    let mut seen = HashSet::new();
    for _ in 0..MAX_PAGES {
        let result = fetch(&page).ok()?;
        if result.status != 200 {
            return None;
        }
        let profiles: Value = serde_json::from_slice(&result.body).ok()?;
        for profile in profiles["inferenceProfileSummaries"].as_array()? {
            if profile["status"] == "ACTIVE"
                && let Some(id) = profile["inferenceProfileId"].as_str()
                && profile["models"].as_array().is_some_and(|models| {
                    models.iter().any(|model| {
                        model["modelArn"]
                            .as_str()
                            .and_then(|arn| arn.split_once(":foundation-model/"))
                            .is_some_and(|(_, base)| active.contains(base))
                    })
                })
            {
                if id.len() > 2048 || ids.len() >= crate::provider::MAX_MODELS {
                    return None;
                }
                ids.insert(id.to_owned());
            }
        }
        let token = match &profiles["nextToken"] {
            Value::Null => return Some(()),
            Value::String(token) if token.is_empty() => return Some(()),
            value => value.as_str()?,
        };
        if token.len() > 2048 || !seen.insert(token.to_owned()) {
            return None;
        }
        page.url = format!("{first}&nextToken={}", super::s3::encode(token, true));
    }
    None
}
