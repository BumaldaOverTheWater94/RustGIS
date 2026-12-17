use super::request::Endpoint;
use super::*;
use crate::provider::{self, ToolDef, Turn, chat_request, parse_reply};
use serde_json::{Value, json};

const RUNTIME: &str = "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1";
const MANTLE: &str = "https://bedrock-mantle.us-east-1.api.aws/v1";

#[test]
fn mantle_hosted_gpt_uses_its_model_path() {
    let ep = Endpoint::parse(MANTLE).unwrap();
    for (model, path) in [
        ("chat/openai.gpt-5.4", "/openai/v1/chat/completions"),
        ("responses/openai.gpt-6.2-astra", "/openai/v1/responses"),
        ("chat/openai.gpt-oss-20b", "/v1/chat/completions"),
    ] {
        for stream in [false, true] {
            let req = ep.prepare(json!({"model": model, "stream": stream})).unwrap();
            assert_eq!(req.url, format!("https://bedrock-mantle.us-east-1.api.aws{path}"));
        }
    }
}

fn example_tool() -> ToolDef {
    ToolDef {
        name: "locate",
        description: "Locate a city",
        schema: json!({"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}),
    }
}

#[test]
fn only_regional_origins_receive_credentials() {
    for url in [
        "https://bedrock-mantle.us-east-1.api.aws.evil.test/v1",
        "https://bedrock-runtime.foo@evil.amazonaws.com/openai/v1",
        "http://bedrock-mantle.us-east-1.api.aws/v1",
    ] {
        assert!(Endpoint::parse(url).is_none());
    }
    let mut cfg = Config::from_env("bedrock");
    cfg.base_url = "https://example.com".into();
    cfg.key = "fixture".into();
    assert!(cfg.missing().is_some());
    assert!(provider::models_request(&cfg).headers.is_empty());
    assert!(chat_request(&cfg, "", &[], &[]).headers.is_empty());
    assert!(!provider::usable_choice("bedrock", true));
    assert!(!provider::usable_choice("bedrock-mantle", true));
}

#[test]
fn each_api_preserves_tools_images_and_history() {
    let tools = [example_tool()];
    let image = "data:image/png;base64,YWJj";
    for (host, api, suffix) in [
        (RUNTIME, "invoke", "/invoke"),
        (RUNTIME, "converse", "/converse"),
        (RUNTIME, "chat", "/openai/v1/chat/completions"),
        (RUNTIME, "responses", "/openai/v1/responses"),
        (RUNTIME, "messages", "/anthropic/v1/messages"),
        (MANTLE, "chat", "/v1/chat/completions"),
        (MANTLE, "responses", "/v1/responses"),
        (MANTLE, "messages", "/anthropic/v1/messages"),
    ] {
        let req = Endpoint::parse(host).unwrap().prepare(json!({
            "model":format!("{api}/us.anthropic.claude-haiku-4-5-20251001-v1:0"),
            "tools":[{"type":"function","function":{"name":tools[0].name,"description":tools[0].description,"parameters":tools[0].schema}}],
            "messages":[
                {"role":"system","content":"system prompt"},
                {"role":"user","content":[{"type":"image_url","image_url":{"url":image}},{"type":"text","text":"question"}]},
                {"role":"assistant","tool_calls":[{"id":"tool-1","function":{"name":"locate","arguments":"{\"city\":\"Paris\"}"}}]},
                {"role":"tool","tool_call_id":"tool-1","content":"result"}
            ]
        })).unwrap();
        assert!(req.url.ends_with(suffix));
        let data = req.body.to_string();
        for value in ["system prompt", "question", "YWJj", "locate", "Paris", "tool-1", "result"] {
            assert!(data.contains(value), "{api} lost {value}");
        }
        if api == "responses" {
            assert_eq!(req.body["store"], false);
        }
    }
    assert!(Endpoint::parse(MANTLE).unwrap().prepare(json!({"model":"converse/x"})).is_err());
}

#[test]
fn responses_stream_preserves_call_arguments_and_detects_truncation() {
    let req = Endpoint::parse(MANTLE).unwrap().prepare(json!({"model":"responses/openai.gpt-oss-20b","stream":true})).unwrap();
    let mut decoder = reply::Stream::new(&req);
    let mut bytes = Vec::new();
    for event in [
        json!({"type":"response.output_item.added","output_index":3,"item":{"type":"function_call","call_id":"c","name":"locate"}}),
        json!({"type":"response.function_call_arguments.delta","output_index":3,"delta":"{\"city\":\"Paris\"}"}),
        json!({"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":4,"output_tokens":7}}}),
    ] {
        for byte in format!("data: {event}\r\n\r\n").bytes() {
            bytes.extend(decoder.feed(&[byte]).unwrap());
        }
    }
    bytes.extend(decoder.end().unwrap());
    let response = crate::HttpResponse { status: 200, headers: vec![], body: bytes };
    let parsed = parse_reply(crate::Api::OpenAi, &response).unwrap();
    assert_eq!(parsed.calls[0].args["city"], "Paris");
    assert_eq!(parsed.usage.unwrap().output, 7);
    assert!(reply::Stream::new(&req).end().is_err());
}

#[test]
#[ignore = "one billable request to the selected Bedrock API"]
fn live_bedrock() {
    let provider = std::env::var("RUSTGIS_ASSISTANT_PROVIDER").unwrap();
    assert!(selected(&provider));
    let mut cfg = Config::from_env(&provider);
    cfg.model = std::env::var("RUSTGIS_ASSISTANT_MODEL").unwrap();
    assert!(cfg.missing().is_none());
    let mode = std::env::var("RUSTGIS_BEDROCK_TEST").unwrap_or_default();
    if mode == "list" {
        let response = crate::http::send(&provider::models_request(&cfg)).unwrap();
        assert!(!provider::parse_models(cfg.api(), &response).unwrap().is_empty());
        return;
    }
    let mut pictures = Vec::new();
    let mut tools = Vec::new();
    let question = match mode.as_str() {
        "tool" => {
            tools.push(example_tool());
            "Call locate with city Paris. Use the tool now."
        }
        "image" => {
            let img = image::RgbImage::from_pixel(64, 64, image::Rgb([255, 0, 0]));
            let mut data = std::io::Cursor::new(Vec::new());
            img.write_to(&mut data, image::ImageFormat::Png).unwrap();
            pictures.push(crate::attach::Picture {
                name: "test.png".into(),
                data: data.into_inner(),
                mime: "image/png",
                width: 64,
                height: 64,
                original: (64, 64),
            });
            "Reply in one word with the main color shown."
        }
        _ => "Reply only OK.",
    };
    let mut req = chat_request(&cfg, "Answer briefly.", &[Turn::User(question.into(), pictures)], &tools);
    let mut body: Value = serde_json::from_str(req.body.as_deref().unwrap()).unwrap();
    body["max_completion_tokens"] = json!(if mode == "tool" { 512 } else { 128 });
    req.body = Some(body.to_string());
    let response = crate::http::send(&req).unwrap();
    let reply = parse_reply(cfg.api(), &response).unwrap();
    match mode.as_str() {
        "tool" => assert!(reply.calls.iter().any(|c| c.name == "locate" && c.args["city"] == "Paris")),
        "image" => assert!(reply.text.to_lowercase().contains("red")),
        _ => assert!(reply.text.to_uppercase().contains("OK") && !reply.text.contains("<reasoning>")),
    }
}
