@demo @console @critical
Feature: Demo - Console Admin Path

  As an API owner (Parzival, tenant-admin of HIGH-FIVE)
  I want to manage applications, subscriptions, and monitor API usage
  So that I can control access to my APIs

  @smoke @demo-console
  Scenario: Admin navigates console and monitors APIs
    # 7. Login Console OIDC → dashboard admin
    Given I am logged in to Console as "parzival" from team "high-five"
    When I access the Console dashboard
    Then I see the Console admin dashboard

    # 8. List applications → subscription management page
    When I navigate to subscription management
    Then I see the subscription requests list

    # 9. Verify application management is ready
    Then the application management controls are visible

    # 10. View API monitoring → metrics visible
    When I navigate to the analytics dashboard
    Then I see the API monitoring page

  @regression @pi2-demo @subscribed-echo @cab-3318
  Scenario: Publish and consume the demo HTTP echo contract on the local Compose gateway
    Given the bootstrap tenant administrator signs in to the Compose console
    When I register "specs/uac/demo-httpbin.uac.json" as a lifecycle draft in the console
    And I validate the draft and deploy it to dev in the console
    And I subscribe a demo application while the console session alone stays refused by the gateway
    Then I can publish it in the console and receive the authorized echo within ten seconds
    And the unsubscribed console session bearer token is rejected by the gateway
    When a fresh viewer verifies the dev deployment, creates an application and subscribes with a plan requiring no approval
    Then the viewer's one-time key returns HTTP 200 directly and the private reports pass verification
