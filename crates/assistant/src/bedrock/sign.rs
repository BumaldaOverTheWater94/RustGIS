//! Sign the final HTTP request on the worker. Never put IAM secrets in settings.
use super::{SIGV4, region, s3};
use crate::provider::HttpRequest;
use serde_json::Value;

type Headers = Vec<(String, String)>;

fn exported(bytes: &[u8]) -> Result<s3::Credentials, String> {
    let error = "The AWS CLI did not return valid process credentials.";
    let v: Value = serde_json::from_slice(bytes).map_err(|_| error)?;
    if v["Version"] != 1 {
        return Err(error.into());
    }
    Ok(s3::Credentials {
        access_key_id: v["AccessKeyId"].as_str().ok_or(error)?.into(),
        secret_access_key: v["SecretAccessKey"].as_str().ok_or(error)?.into(),
        session_token: v["SessionToken"].as_str().map(String::from),
    })
}

fn credentials() -> Result<s3::Credentials, String> {
    let env = |key: &str| std::env::var(key).ok().filter(|s| !s.is_empty());
    let profile = env("AWS_PROFILE").unwrap_or_else(|| "default".into());
    match env("RUSTGIS_BEDROCK_USE_AWS_CREDENTIALS").as_deref() {
        Some("cli") => {
            let result = std::process::Command::new("aws")
                .args(["configure", "export-credentials", "--format", "process", "--profile", &profile])
                .output()
                .map_err(|_| "Cannot run aws configure export-credentials. Install the AWS CLI v2.")?;
            if !result.status.success() {
                return Err("The AWS CLI could not export credentials. Check AWS_PROFILE and your sign-in.".into());
            }
            exported(&result.stdout)
        }
        Some("1" | "true") => match (env("AWS_ACCESS_KEY_ID"), env("AWS_SECRET_ACCESS_KEY")) {
            (Some(access_key_id), Some(secret_access_key)) => {
                Ok(s3::Credentials { access_key_id, secret_access_key, session_token: env("AWS_SESSION_TOKEN") })
            }
            (None, None) => s3::load_profile(&profile).credentials.ok_or_else(|| {
                "No static keys in this AWS profile. For SSO or AssumeRole set RUSTGIS_BEDROCK_USE_AWS_CREDENTIALS=cli.".into()
            }),
            _ => Err("Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.".into()),
        },
        _ => Err("AWS credentials are disabled for Bedrock.".into()),
    }
}

/// The only requests that use the machine's identity have the explicit preset's
/// signing marker and an AWS destination. A bearer key never triggers discovery.
pub(crate) fn headers(req: &HttpRequest) -> Result<Option<Headers>, String> {
    if !req.headers.iter().any(|(k, v)| k == "Authorization" && v == SIGV4) {
        return Ok(None);
    }
    sign(req, &s3::signing_date(), credentials).map(Some)
}

fn sign(req: &HttpRequest, date: &str, resolve: impl FnOnce() -> Result<s3::Credentials, String>) -> Result<Headers, String> {
    let invalid = "Invalid AWS destination for Bedrock.";
    let (host, path) = req.url.strip_prefix("https://").and_then(|s| s.split_once('/')).ok_or(invalid)?;
    let (service, region) = ["bedrock", "bedrock-mantle", "catalog"]
        .into_iter()
        .find_map(|service| region(host, service).map(|r| (service, r)))
        .ok_or(invalid)?;
    let service = if service == "catalog" { "bedrock" } else { service };
    let cr = resolve()?;
    s3::check_credentials(&cr)?;
    let mut headers: Headers = req.headers.iter().filter(|(k, _)| k != "Authorization").cloned().collect();
    headers.push(("x-amz-date".into(), date.into()));
    if let Some(token) = &cr.session_token {
        headers.push(("x-amz-security-token".into(), token.clone()));
    }
    headers.push(("host".into(), host.into()));
    let (path, query) = path.split_once('?').unwrap_or((path, ""));
    // Unlike S3, Bedrock canonicalizes the already escaped wire path again.
    let canonical = s3::Request {
        method: req.method,
        path: &format!("/{}", s3::encode(path, false)),
        query,
        headers: &headers,
        payload_hash: &s3::payload_hash(req.body.as_deref().unwrap_or_default().as_bytes()),
    };
    let authorization = s3::authorization(&canonical, region, service, date, &cr);
    headers.pop(); // ureq supplies Host.
    headers.push(("Authorization".into(), authorization));
    Ok(headers)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signs_the_encoded_profile_and_exact_body_with_the_session_token() {
        let mut req = HttpRequest {
            method: "POST",
            url: concat!(
                "https://bedrock-runtime.us-east-1.amazonaws.com/model/",
                "arn%3Aaws%3Abedrock%3Aus-east-1%3A123456789012%3Ainference-profile%2Ftest%3A0/converse"
            )
            .into(),
            headers: vec![("Content-Type".into(), "application/json".into()), ("Authorization".into(), SIGV4.into())],
            body: Some("{}".into()),
        };
        let creds = || exported(br#"{"Version":1,"AccessKeyId":"test-id","SecretAccessKey":"test-secret","SessionToken":"test-token"}"#);
        let date = "20261217T120000Z";
        let signed = sign(&req, date, creds).unwrap();
        assert!(signed.contains(&("x-amz-security-token".into(), "test-token".into())));
        // Independently computed with OpenSSL, including %253A and %252F in the canonical path.
        assert!(signed.iter().any(
            |(k, v)| k == "Authorization" && v.ends_with("Signature=084abeaf93a9423f71b192c1764165974254bd745a6c7b1f3c9a8910b55249d4")
        ));
        req.body = Some("{ }".into());
        assert_ne!(signed, sign(&req, date, creds).unwrap());
        req.url = "https://bedrock-mantle.us-east-1.api.aws/v1/chat/completions".into();
        assert!(sign(&req, date, creds).unwrap().iter().any(|(_, v)| v.contains("/us-east-1/bedrock-mantle/aws4_request")));
        req.url = "https://bedrock-runtime.us-east-1.amazonaws.com.example.org/model/x/converse".into();
        assert!(sign(&req, date, || panic!("unexpected credential lookup")).is_err());
    }
}
