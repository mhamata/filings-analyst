// ECO · Economic calendar: the existing economic schedule (importance filter,
// previous and actual values, saved events, ICS download), published agency
// readings and filing mentions, in a window. No consensus column: economic
// forecasts are excluded from this product's sources by decision.
import { HostedCalendar } from "./calendarHost";

export function ECOWindow() {
  return <HostedCalendar kind="economic" />;
}
