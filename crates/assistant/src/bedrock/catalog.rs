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
    let mut ids = Vec::new();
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
                ids.push(json!({"id":id}));
            }
        }
    }
    let first = format!("{origin}/inference-profiles?maxResults=1000");
    let mut page = HttpRequest { url: first.clone(), ..req.clone() };
    let mut seen = HashSet::new();
    loop {
        let result = fetch(&page)?;
        if result.status == 403 {
            log::warn!("Bedrock refused ListInferenceProfiles. Enter an inference profile ID manually.");
            break;
        }
        if result.status != 200 {
            return Ok(result);
        }
        let profiles: Value = serde_json::from_slice(&result.body).map_err(|_| "Invalid Bedrock profile catalog.")?;
        for profile in profiles["inferenceProfileSummaries"].as_array().ok_or("Missing Bedrock profiles.")? {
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
                ids.push(json!({"id":id}));
            }
        }
        let Some(token) = profiles["nextToken"].as_str().filter(|s| !s.is_empty()) else { break };
        if !seen.insert(token.to_owned()) {
            return Err("Bedrock repeated a profile page token.".into());
        }
        page.url = format!("{first}&nextToken={}", super::s3::encode(token, true));
    }
    response.body = json!({"data":ids}).to_string().into_bytes();
    Ok(response)
}
