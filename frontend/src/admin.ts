/**
 * What the administrator pages do in the browser beyond plain HTML, which
 * they still work as without it (docs/decisions/0019).
 */
import {
  copyButtons,
  printButtons,
  showPasswordsButtons,
} from "./admin/buttons";
import { suggest } from "./admin/combobox";
import {
  followPicks,
  followTyped,
  followUnits,
  followWas,
} from "./admin/hints";
import { showLocalTimes } from "./admin/local-times";
import { guardRetire } from "./admin/retire";
import { followTotals } from "./admin/running-totals";
import { settleOnLoad } from "./admin/settle-on-load";
import { sendOnce } from "./admin/single-use-forms";
import { holdTooLong } from "./admin/too-long";
import { followWebSearch } from "./admin/web-search";
import { takeSeparatorFrom } from "./shared/quantity";

takeSeparatorFrom(document.documentElement);
settleOnLoad(document);
guardRetire(document);
sendOnce(window);
printButtons(document);
copyButtons(document);
showPasswordsButtons(document);
showLocalTimes(document);
followPicks(document);
followTyped(document);
followUnits(document);
followWas(document);
followTotals(document);
followWebSearch(document);
holdTooLong(document);
for (const input of document.querySelectorAll<HTMLInputElement>(
  "input[data-suggest]",
)) {
  suggest(input, { go: (href) => location.assign(href) });
}
