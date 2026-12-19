use super::LlmProvider;

#[test]
fn regression_azure_provider_alias() {
    for name in ["azure_openai", "azure-openai", "azureopenai"] {
        let provider: LlmProvider = serde_json::from_value(name.into()).unwrap();
        assert_eq!(provider, LlmProvider::AzureOpenAi);
    }

    assert_eq!(
        serde_json::to_value(LlmProvider::AzureOpenAi).unwrap(),
        "azureopenai"
    );
}
