import { chooseCalendarCompanyPage as chooseInStore } from "./companySelection";
import { CALENDAR_COMPANY_LIMIT, type CalendarCompanyPage } from "./trackedCompanies";
import { useCalendarViewStore } from "./viewState";

export function CalendarCompanyPager({ page }: { page: CalendarCompanyPage }) {
  const store = useCalendarViewStore();
  const chooseCalendarCompanyPage = (selected: CalendarCompanyPage, index: number) => chooseInStore(selected, index, store);
  if (!page.pool.length) return <p className="calendar-company-coverage" role="status">Your watchlist is empty. Add a company or choose Tracked companies to view earnings. Economic schedules remain available.</p>;
  const waitingForMode = page.runtimeKey === "pending";
  return <section className="calendar-company-pager" aria-label="Earnings company selection">
    <p className="calendar-company-coverage" aria-live="polite">Companies {page.start + 1}–{page.start + page.symbols.length} of {page.pool.length}{page.scope === "watchlist" ? " watched" : " tracked"}. Dates and reported exhibits cover this selection.</p>
    {page.count > 1 && <div className="calendar-company-controls">
      <button type="button" disabled={waitingForMode || !page.index} onClick={() => chooseCalendarCompanyPage(page, page.index - 1)}>Previous companies</button>
      <label>Company page <select aria-label="Earnings company page" value={page.index} disabled={waitingForMode} onChange={(event) => chooseCalendarCompanyPage(page, Number(event.target.value))}>
        {Array.from({ length: page.count }, (_, index) => <option key={index} value={index}>{index + 1} of {page.count} · {index * CALENDAR_COMPANY_LIMIT + 1}–{Math.min((index + 1) * CALENDAR_COMPANY_LIMIT, page.pool.length)}</option>)}
      </select></label>
      <button type="button" disabled={waitingForMode || page.index + 1 >= page.count} onClick={() => chooseCalendarCompanyPage(page, page.index + 1)}>Next companies</button>
    </div>}
    <details><summary>Companies in this selection</summary><p className="calendar-company-symbols">{page.symbols.join(", ")}</p></details>
  </section>;
}
