/**
 * The site's pages a page leads to (phone-width.spec.ts), read the same
 * way from a page the crawl fetches without showing it (crawl-pages.ts)
 * and from a page shown.
 */

/** What `defineLeadsTo` gives each page's window. */
export type LeadsTo = {
  /**
   * The site's pages `doc` leads to, path and query, with `base` the
   * address its links are relative to.
   */
  leadsTo(doc: Document, base: string): string[];
};

/**
 * Gives each page `leadsTo`, for the page itself and for each page the
 * crawl fetches and reads without showing it: an init script
 * (`context.addInitScript`). A page leads to its links, each choice of a
 * form that only picks a page (a GET form with a list), and each page a
 * lone button opens (a GET form with nothing to fill in, such as one
 * asking to confirm).
 */
export function defineLeadsTo(): void {
  (window as unknown as LeadsTo).leadsTo = (doc, base) => {
    // As the browser resolves an element's href or a form's action: one
    // missing or empty is the page's own address.
    const at = (address: string | null) => new URL(address ?? "", base);
    const links = [...doc.querySelectorAll("a[href]")].map((link) =>
      at(link.getAttribute("href")),
    );
    const choices = [
      ...doc.querySelectorAll<HTMLSelectElement>(
        'form[method="get"] select[name]',
      ),
    ].flatMap((select) => {
      // The form the list belongs to, which a form attribute may name.
      const form = select.form;
      if (form === null) {
        return [];
      }
      return [...select.options]
        .filter((option) => option.value !== "")
        .map((option) => {
          const url = at(form.getAttribute("action"));
          url.searchParams.set(select.name, option.value);
          return url;
        });
    });
    const buttons = [
      ...doc.querySelectorAll(
        'form[method="get"]:has(button):not(:has(input, select))',
      ),
    ].map((form) => at(form.getAttribute("action")));
    const here = new URL(base).origin;
    return [...links, ...choices, ...buttons]
      .filter(
        (url) =>
          url.origin === here &&
          !url.pathname.startsWith("/static/") &&
          !url.pathname.startsWith("/api/"),
      )
      .map((url) => {
        // What a page says after a change is not another page, nor is its
        // list sorted or sized otherwise (docs/decisions/0019, Lists).
        for (const same of ["notice", "sort", "order", "per"]) {
          url.searchParams.delete(same);
        }
        return url.pathname + url.search;
      });
  };
}
