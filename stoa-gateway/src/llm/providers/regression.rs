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

#[test]
fn regression_cab3110_llm_idle_subscriptions_are_removed() {
    let capacity = std::sync::Arc::new(super::Capacity {
        limit: 2,
        share: 2,
        active: Default::default(),
    });
    for i in 0..1024 {
        let key = i.to_string();
        let a = capacity.clone().acquire(&key).unwrap();
        let b = capacity.clone().acquire(&key).unwrap();
        assert_eq!(capacity.clone().acquire(&key).err(), Some("subscription"));
        assert_eq!(capacity.clone().acquire("other").err(), Some("provider"));
        drop(a);
        assert_eq!(capacity.active.lock().subscriptions[&key], 1);
        drop(b);
        assert!(capacity.active.lock().subscriptions.is_empty());
    }
}
