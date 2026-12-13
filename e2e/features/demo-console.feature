Feature: Demo - Console Admin Path

  As a tenant administrator
  I want to manage applications, subscriptions, and monitor API usage
  So that I can control access to my APIs

  @regression @pi2-demo
  Scenario: Publish the demo UAC contract through the Compose console and repeat without duplicates
    Given the bootstrap tenant administrator signs in to the Compose console
    When I register the demo HTTPBin UAC as a lifecycle draft
    And I validate the demo draft and deploy it to dev
    And I publish the synced dev deployment in the console
    Then the authorized demo route returns the expected echo within ten seconds of publication

    When I register the demo HTTPBin UAC as a lifecycle draft
    And I validate the demo draft and deploy it to dev
    And I publish the synced dev deployment in the console
    Then the authorized demo route returns the expected echo within ten seconds of publication

  @demo @console @critical @smoke @demo-console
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
