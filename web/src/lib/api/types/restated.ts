/** #1155: a ticket criterion that restates a finding the design review decided to leave as is. */
export interface Restated {
  ticket: string
  criterion: string
  /** the rejected change behind the finding: "Reopen the finding" reopens it */
  pin_id: string
  finding: string
  screen: string
  /** the finding's line in the ticket's `## Decided in the design review` section */
  line: string
}
export interface RestatedCheck { restated: Restated[] }
