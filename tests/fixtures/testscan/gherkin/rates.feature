@SYS-1
Feature: Rate bounds

  # RC-1
  @TC-1
  Scenario Outline: SW-1 accepts a valid rate
    Given a valid <rate> for TR-1
    Examples:
      | rate |
      | 5    |

  Scenario: SPEC-1 stops the pump
    # TC-2
    Given a stopped pump
