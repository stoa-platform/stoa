use super::{build_chat_completions_url, make_azure_config, AzureTransformError};

#[test]
fn regression_azure_blank_required_fields() {
    let endpoint = "https://example.openai.azure.com";
    for blank in ["", "   ", "\t\n"] {
        let config = make_azure_config(endpoint, blank, "2024-12-01-preview", "");
        assert_eq!(
            build_chat_completions_url(&config),
            Err(AzureTransformError::MissingDeployment)
        );

        let config = make_azure_config(endpoint, "gpt-4o", blank, "");
        assert_eq!(
            build_chat_completions_url(&config),
            Err(AzureTransformError::MissingApiVersion)
        );
    }
}
