// CAL · Earnings calendar: the existing earnings calendar (upcoming and
// reported, company pager, announcement details, risk-heading context) in a
// window. A company chip loads that issuer into this window's link group.
// The prototype's EPS-surprise pill is not shown: surprise needs consensus
// estimates, which are not in this product's sources.
import { HostedCalendar } from "./calendarHost";

export function CALWindow() {
  return <HostedCalendar kind="earnings" />;
}
