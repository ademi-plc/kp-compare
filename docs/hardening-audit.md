# MVP hardening audit

Scope: parsers, normalization, comparison, HTTP uploads; no matching threshold changes.

Hypotheses recorded before production changes:

1. Number grouping is not validated before separators are removed: `12 34,56`,
   `1,2.34` may become plausible money. Boolean values may become 1/0.
   Apostrophe thousands are not supported. Test these against valid grouped money.
2. A conflicting imprecise XLSX delivery duration may leave a stale exact day count.
   Test `7 дней` followed by `по согласованию`.
3. `Decimal.quantize` may fail for valid finite prices with a large ratio. Test
   prices `1e-30` and `1`, including HTTP serialization.
4. Uploads have no byte cap: Starlette spools the entire multipart file before
   endpoint validation; limiting only copyfileobj would be too late. Test bounded
   multipart processing with a reduced test limit, including streamed requests.
5. Reordered tables, metadata/signature tables, duplicate SKU, differing numeric
   specifications, currencies, units and quantities may expose false matches or
   lost rows. Keep behavior if regression/adversarial fixtures already pass.
6. Dollar/ruble prefix amounts are parsed by parse_decimal but document-total
   recognition may reject them. Test all three formats with explicit total labels.

Reproduction commands and outcomes are recorded below after running tests.

## Confirmed results

Initial `tests/test_hardening.py`: 13 failures / 39 passes, before production edits.

- 4 failures: malformed thousands grouping was stripped before validation.
- 2 failures: bool followed Python's int branch.
- 2 failures: properly grouped apostrophe thousands were unsupported (missing
  supported format, not wrong arithmetic).
- 1 failure: imprecise XLSX duration did not invalidate an earlier exact duration.
  DOCX/PDF already handled this; additional tests passed without changes there.
- 1 failure: finite large price ratio exceeded the default Decimal precision.
- 3 failures: total-label validation rejected currency prefixes in XLSX/DOCX/PDF.
  `parse_decimal("RUB 12 500")` itself was already correct.

Fix progression: 13 → 5 → 4 → 3 → 0 failures. Added DOCX/PDF duration checks:
54 hardening tests passed; full suite then passed 290 tests.

Additional confirmed reproductions (both failed before fixes):

- A labeled supplier footer after an XLSX product was treated as another product.
- A 26 MiB streamed multipart file was fully accepted for parsing (422 for invalid
  XLSX, instead of 413 for size). Multipart is now bounded before UploadFile
  materialization; tests cover boundary size, mixed valid/oversized files and
  interrupted stream cleanup. The small route adapter uses Starlette internals
  (`_form`, multipart callbacks); preserve its regression tests on dependency upgrades.

Already safe in tested cases: numeric-spec fuzzy rejection, inventory conservation
with duplicate SKU, currency mismatch/missing currency, unit mismatch, nonpositive
prices, net-vs-gross totals, technical Unicode names, banking/contact/signature
fixtures across all formats. Matching thresholds and unit semantics were not changed.

Remaining limitations are documented in README: compressed-file expansion,
large document complexity, JSON item counts, PDF concurrency and difficult layouts
are not solved by the upload byte cap. No OCR or speculative parser redesign added.

Final verification: 311 tests passed (2 existing Starlette/AnyIO deprecation
warnings). `pip check` and `git diff --check` passed. No commit created.
