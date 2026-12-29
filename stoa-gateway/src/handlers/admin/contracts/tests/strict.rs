use super::*;

#[tokio::test]
async fn regression_cab3313_unconditional_replacement_and_delete_are_inert() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("contracts.json");
    let state = AppState::new(Config {
        admin_api_token: Some("secret".into()),
        contract_state_path: Some(path.clone()),
        ..Default::default()
    });
    let app = build_full_admin_router(state.clone());
    let post = ("POST", KEY);
    let delete = ("DELETE", KEY);
    let (status, tag) = send(&app, post, Some(sample_contract_json()), None).await;
    assert_eq!(status, StatusCode::CREATED);
    let saved = std::fs::read(&path).unwrap();
    let before = state.contract_registry.get(KEY).unwrap();
    for (condition, expected) in [
        (None, StatusCode::PRECONDITION_REQUIRED),
        (
            Some(("if-none-match", "\"different\"")),
            StatusCode::PRECONDITION_REQUIRED,
        ),
        (
            Some(("if-none-match", tag.as_deref().unwrap())),
            StatusCode::PRECONDITION_REQUIRED,
        ),
        (
            Some(("if-none-match", "*")),
            StatusCode::PRECONDITION_FAILED,
        ),
    ] {
        for (req, body) in [(post, Some(contract_version("2.0.0"))), (delete, None)] {
            assert_eq!(
                send(&app, req, body, condition).await,
                (expected, None),
                "{req:?} {condition:?}"
            );
            assert_eq!(
                state.contract_registry.get(KEY).unwrap().version,
                before.version
            );
            assert_eq!(send(&app, ("GET", KEY), None, None).await.1, tag);
            assert_eq!(state.route_registry.count(), 1);
            assert_eq!(state.tool_registry.count(), 1);
            assert_eq!(std::fs::read(&path).unwrap(), saved);
        }
    }
    let condition = Some(("if-match", tag.as_deref().unwrap()));
    let (status, next) = send(&app, post, Some(contract_version("2.0.0")), condition).await;
    assert_eq!(status, 200);
    assert_eq!(
        send(
            &app,
            delete,
            None,
            Some(("if-match", next.as_deref().unwrap()))
        )
        .await
        .0,
        200
    );
}
#[tokio::test]
async fn regression_cab3313_quarantine_requires_a_condition() {
    let state = create_test_state(Some("secret"));
    let app = build_full_admin_router(state.clone());
    state
        .contract_registry
        .quarantined
        .write()
        .insert(KEY.into(), sample_contract_json());
    for req in [("DELETE", KEY), ("POST", KEY)] {
        let body = (req.0 == "POST").then(sample_contract_json);
        assert_eq!(send(&app, req, body, None).await.0, 428);
        assert!(state.contract_registry.quarantined.read().contains_key(KEY));
        assert_eq!(state.route_registry.count(), 0);
    }
    assert_eq!(
        send(&app, ("DELETE", KEY), None, Some(("if-none-match", "*")))
            .await
            .0,
        200
    );
}
#[tokio::test]
async fn regression_cab3313_transition_retains_explicit_conditions() {
    let c = Config {
        contract_require_precondition: false,
        admin_api_token: Some("secret".into()),
        ..Default::default()
    };
    let app = build_full_admin_router(AppState::new(c));
    let post = ("POST", KEY);
    assert_eq!(
        send(&app, post, Some(sample_contract_json()), None).await.0,
        201
    );
    assert_eq!(
        send(
            &app,
            post,
            Some(sample_contract_json()),
            Some(("if-none-match", "*"))
        )
        .await
        .0,
        412
    );
    assert_eq!(
        send(&app, post, Some(contract_version("2.0.0")), None)
            .await
            .0,
        200
    );
    let condition = Some(("if-none-match", "\"different\""));
    assert_eq!(
        send(&app, post, Some(sample_contract_json()), condition)
            .await
            .0,
        200
    );
    assert_eq!(send(&app, ("DELETE", KEY), None, condition).await.0, 200);
    assert_eq!(
        send(&app, post, Some(sample_contract_json()), None).await.0,
        201
    );
    assert_eq!(send(&app, ("DELETE", KEY), None, None).await.0, 200);
}
