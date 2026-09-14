"use strict";

(() => {
  const state = { selectedFiles: [], comparisonResult: null, loading: false, exporting: false };
  const $ = (id) => document.getElementById(id);
  const MAX_BYTES = 25 * 1024 * 1024;
  const warningText = {
    no_items_extracted: "Файл прочитан, но товарные позиции не удалось уверенно извлечь.",
    some_items_missing_unit_price: "Для части позиций не удалось определить цену за единицу.",
    pdf_pages_without_text: "В PDF есть страницы без доступного текстового слоя. Данные с них могли не попасть в сравнение.",

    price_basis_unknown: "База цены по НДС не подтверждена. Победитель не определён; проверьте предложения.",
    price_basis_mismatch: "Цены с НДС и без НДС несопоставимы. Победитель не определён.",
    exact_sku_spec_conflict: "Одинаковый артикул, но характеристики или единицы различаются. Позиции не объединены; требуется проверка.",
    exact_name_spec_conflict: "Одинаковое название, но характеристики или единицы различаются. Позиции не объединены; требуется проверка.",

    document_item_sets_differ: "В предложениях различается набор товаров.",
    document_totals_not_comparable: "Общие суммы КП нельзя напрямую сравнивать.",
    document_quantities_not_comparable: "Количество товаров различается или не указано. Итоги могут быть несопоставимы.",
    currencies_differ: "В предложениях используются разные валюты.",
    currency_missing: "Для части предложений не определена валюта.",
    units_differ: "У поставщиков различаются единицы измерения.",
    unit_missing: "Для части предложений не указана единица измерения.",
    unit_price_missing: "Для части предложений отсутствует цена за единицу. Сравнены только известные цены.",
    fuzzy_match_used: "Позиции сопоставлены по похожему названию — рекомендуется проверить.",
    ambiguous_fuzzy_candidates: "Некоторые похожие позиции не сопоставлены из-за неоднозначности.",
    ambiguous_exact_candidates: "Найдены неоднозначные повторы артикулов или названий. Проверьте позиции.",
    vendor_name_missing: "Название части поставщиков не определено; показаны имена файлов.",
    invalid_unit_price: "Обнаружена некорректная цена за единицу. Она не использована для сравнения.",
    invalid_document_total: "Обнаружена некорректная итоговая сумма документа.",
    document_total_missing: "Не все поставщики указали итог. Сравнены только известные суммы.",
    price_difference_out_of_range: "Разницу цен не удалось надёжно рассчитать. Проверьте исходные значения."
  };

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }

  function offerPrice(offer) { return offer.unit_price ?? offer.unit_price_net; }
  function priceBasis(offer) {
    if (offer.unit_price != null) return offer.unit_price_net != null ? "База НДС неизвестна" : ({net: "Без НДС", gross: "С НДС"}[offer.price_basis] || "База НДС неизвестна");
    return offer.unit_price_net != null ? "Без НДС" : "Цена не указана";
  }
  function supplier(doc) { return doc.vendor_name || doc.source_file || "Поставщик без названия"; }
  function code(currency) { return typeof currency === "string" ? currency.trim().toUpperCase() : ""; }

  // Keep the coefficient as text. Only the exponent (a digit position) is numeric.
  function decimalParts(value) {
    const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(String(value));
    if (!match) return null;
    const exponent = Number(match[4] || 0);
    if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 1000) return null;
    const digits = match[2] + (match[3] || "");
    const point = match[2].length + exponent;
    let integer, fraction;
    if (point <= 0) { integer = "0"; fraction = "0".repeat(-point) + digits; }
    else if (point >= digits.length) { integer = digits + "0".repeat(point - digits.length); fraction = ""; }
    else { integer = digits.slice(0, point); fraction = digits.slice(point); }
    return [match[1] === "-" ? "−" : "", integer.replace(/^0+(?=\d)/, ""), fraction.replace(/0+$/, "")];
  }

  function numberText(value, currency = "") {
    if (value === null || value === undefined || value === "") return "—";
    const parts = decimalParts(value);
    if (!parts) return String(value); // Preserve unusual finite Decimal strings without arithmetic.
    const [sign, integer, fraction] = parts;
    const formattedInteger = integer.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    const unit = code(currency);
    const tail = fraction ? (unit === "USD" || unit === "EUR" ? "." : ",") + fraction.padEnd(2, "0") : "";
    const amount = formattedInteger + tail;
    if (unit === "USD") return sign + "$" + amount;
    if (unit === "EUR") return sign + "€" + amount;
    return sign + amount + (unit === "RUB" ? " ₽" : unit ? " " + unit : "");
  }

  function sizeText(bytes) { return bytes < 1024 ? `${bytes} Б` : bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KiB` : `${(bytes / (1024 * 1024)).toFixed(1)} MiB`; }
  function showError(message = "") { $("upload-error").textContent = message; $("upload-error").hidden = !message; }

  function renderFiles() {
    const list = $("file-list");
    list.replaceChildren();
    state.selectedFiles.forEach((file, index) => {
      const format = file.name.split(".").pop().toUpperCase();
      const row = el("li", null, "file-row");
      row.append(el("span", format, `file-format format-${format.toLowerCase()}`));
      const info = el("div", null, "file-info");
      info.append(el("span", file.name, "file-name"), el("p", sizeText(file.size), "file-size"));
      const remove = el("button", "×", "remove-button");
      remove.type = "button";
      remove.setAttribute("aria-label", `Удалить ${file.name}`);
      remove.disabled = state.loading || state.exporting;
      remove.addEventListener("click", () => {
        if (state.loading || state.exporting) return;
        state.selectedFiles.splice(index, 1);
        clearResult(); showError(); renderFiles();
        $("pick-files").focus();
      });
      row.append(info, remove); list.append(row);
    });
    $("file-count").textContent = state.selectedFiles.length ? `Выбрано ${state.selectedFiles.length} из 5` : "От 2 до 5 файлов";
    $("compare-button").disabled = state.loading || state.exporting || state.selectedFiles.length < 2;
    $("compare-button").textContent = state.loading ? "Анализируем предложения…" : "Сравнить КП →";
    $("clear-files").hidden = !state.selectedFiles.length;
    for (const id of ["clear-files", "pick-files", "file-input", "reset-button"]) $(id).disabled = state.loading || state.exporting;
    $("upload-form").setAttribute("aria-busy", String(state.loading));
  }

  function clearResult() {
    state.comparisonResult = null;
    $("export-error").hidden = true;
    $("export-status").textContent = "";
    $("results").hidden = true;
    document.body.classList.remove("has-results");
    $("status").textContent = "";
  }

  function addFiles(files) {
    if (state.loading || state.exporting) return;
    const incoming = Array.from(files);
    if (!incoming.length) return;
    if (state.selectedFiles.length + incoming.length > 5) return showError("Можно сравнить не более 5 файлов. Удалите лишние и повторите выбор.");
    for (const file of incoming) {
      if (!file.name.trim()) return showError("У одного из файлов отсутствует имя. Выберите файл заново.");
      if (!/\.(xlsx|docx|pdf)$/i.test(file.name)) return showError("Поддерживаются XLSX, DOCX и PDF с текстовым слоем.");
      if (file.size > MAX_BYTES) return showError("Файл превышает допустимый размер 25 MiB (26 214 400 байт).");
    }
    state.selectedFiles.push(...incoming);
    clearResult(); showError(); renderFiles();
  }

  function renderWarnings(codes, target, compact = false) {
    target.replaceChildren();
    const messages = [...new Set((codes || []).map((item) => Object.hasOwn(warningText, item) ? warningText[item] : "Есть дополнительное замечание к данным. Проверьте исходные предложения."))];
    if (!messages.length) return;
    const list = el("ul", null, compact ? "group-warnings" : "");
    for (const message of messages) list.append(el("li", message));
    if (compact) target.append(list);
    else {
      const box = el("details", null, "warnings");
      box.open = true;
      box.append(el("summary", `Обратите внимание · ${messages.length}`), list);
      target.append(box);
    }
  }

  function diagnosticsStatus(diagnostics) {
    if (!diagnostics) return "Диагностика недоступна";
    if (diagnostics.items_extracted === 0) return "Позиции не найдены";
    return diagnostics.warning_codes.length ? "Требуется проверка" : "Обработано";
  }

  function resultNeedsReview(result) {
    return result.documents.some((doc) => !doc.diagnostics || doc.diagnostics.items_extracted === 0 || doc.diagnostics.warning_codes.length);
  }

  function renderDiagnostics(doc, card) {
    const d = doc.diagnostics;
    const block = el("div", null, "extraction-diagnostics");
    block.append(el("h5", "Обработка"));
    block.append(el("p", diagnosticsStatus(d), `badge ${!d || d.items_extracted === 0 || d.warning_codes.length ? "fuzzy" : ""}`));
    if (d) {
      block.append(el("p", `Извлечено позиций: ${d.items_extracted} · С ценой: ${d.items_with_unit_price} · Без цены: ${d.items_without_unit_price}`, "offer-meta"));
      if (d.sheets_scanned != null) block.append(el("p", `Просмотрено видимых листов: ${d.sheets_scanned}`, "offer-meta"));
      if (d.tables_seen != null) block.append(el("p", `Таблиц верхнего уровня: ${d.tables_seen}`, "offer-meta"));
      if (d.pages_total != null) block.append(el("p", `Страниц: ${d.pages_total} · С текстом: ${d.pages_with_text}`, "offer-meta"));
      const warnings = el("div");
      renderWarnings(d.warning_codes, warnings, true);
      block.append(warnings);
    }
    card.append(block);
  }

  function renderDocuments(result) {
    const target = $("documents"); target.replaceChildren();
    result.documents.forEach((doc, index) => {
      const card = el("article", null, "supplier-card");
      card.append(el("p", `ПРЕДЛОЖЕНИЕ ${String(index + 1).padStart(2, "0")}`, "supplier-index"), el("h4", supplier(doc)), el("p", doc.source_file || "", "source"));
      const fields = el("dl");
      const values = [
        ["Валюта", doc.currency || "—"],
        ["Без НДС", numberText(doc.total_net, doc.currency)],
        ["С НДС", numberText(doc.total_gross, doc.currency)],
        ["Доставка", numberText(doc.delivery_cost, doc.currency)],
        ["Срок, дней", doc.lead_time_days ?? "—"],
        ["Условия поставки", doc.delivery_terms, true],
        ["Условия оплаты", doc.payment_terms, true]
      ];
      for (const [label, value, terms] of values) {
        if (terms && !value) continue;
        const field = el("div", null, terms ? "terms" : "");
        field.append(el("dt", label), el("dd", value)); fields.append(field);
      }
      card.append(fields);
      renderDiagnostics(doc, card);
      target.append(card);
    });
  }

  function matchLabel(group) {
    if (group.match_type === "exact_sku") return "По артикулу";
    if (group.match_type === "exact_name") return "По названию";
    if (group.match_type === "fuzzy") return `Похожее название${Number.isFinite(group.confidence) ? ` · ${Math.round(group.confidence * 100)}%` : ""}`;
    return "Проверьте соответствие";
  }

  function needsMatchReview(group) {
    return group.match_type === "fuzzy" || Boolean(group.warnings?.length);
  }

  function matchExplanation(group) {
    if (group.match_type === "exact_sku") return "Совпадает артикул";
    if (group.match_type === "exact_name") return "Совпадает название";
    if (group.match_type === "fuzzy") return "Названия похожи";
    return "Основание сопоставления не указано";
  }

  function renderOfferDetails(group, result) {
    const panel = el("div", null, "match-inspection");
    panel.append(el("h4", matchExplanation(group)));
    if (group.match_type === "fuzzy" && Number.isFinite(group.confidence)) {
      panel.append(el("p", `Сходство названий: ${Math.round(group.confidence * 100)}%`, "offer-meta"));
      panel.append(el("p", "Сходство текста не подтверждает, что товары эквивалентны.", "offer-meta"));
    }
    const warnings = el("div");
    renderWarnings(group.warnings, warnings, true);
    panel.append(warnings);
    const grid = el("div", null, "inspection-offers");
    for (const offer of group.offers) {
      const doc = result.documents.find((item) => item.id === offer.document_id);
      const card = el("article", null, "inspection-offer");
      card.append(el("h5", doc ? supplier(doc) : offer.vendor_name || "Поставщик без названия"));
      const fields = el("dl");
      for (const [label, value] of [
        ["Файл", doc?.source_file], ["Исходное название", offer.raw_name],
        ["Артикул", offer.sku], ["Ед.", offer.unit], ["Количество", numberText(offer.quantity)],
        ["Цена за единицу", numberText(offerPrice(offer), doc?.currency)], ["База цены", priceBasis(offer)]
      ]) {
        const field = el("div");
        field.append(el("dt", label), el("dd", value == null || value === "" ? "—" : value));
        fields.append(field);
      }
      card.append(fields); grid.append(card);
    }
    panel.append(grid);
    return panel;
  }

  function renderMatchedItems(result) {
    const target = $("matched-items"); target.replaceChildren();
    if (!result.matched_items.length) {
      target.append(el("p", "Уверенных совпадений не найдено. Посмотрите несопоставленные позиции и замечания ниже.", "empty-state")); return;
    }
    const filterLabel = el("label", null, "review-filter");
    const filter = el("input"); filter.type = "checkbox";
    filterLabel.append(filter, el("span", "Только требующие проверки"));
    target.append(filterLabel);
    const visibleCount = el("p", null, "offer-meta");
    visibleCount.setAttribute("role", "status");
    target.append(visibleCount);
    const rowPairs = [];
    const scroll = el("div", null, "table-scroll");
    scroll.tabIndex = 0; scroll.setAttribute("role", "region"); scroll.setAttribute("aria-label", "Сравнение цен поставщиков, таблица с горизонтальной прокруткой");
    const table = el("table");
    table.append(el("caption", "Цены за единицу, количество и разница по сопоставленным товарам", "visually-hidden"));
    const head = el("thead"); const header = el("tr");
    for (const label of ["Товар / соответствие", ...result.documents.map(supplier), "Разница цен"]) {
      const cell = el("th", label); cell.scope = "col"; header.append(cell);
    }
    head.append(header); table.append(head);
    const body = el("tbody");
    for (const [index, group] of result.matched_items.entries()) {
      const row = el("tr"); const name = el("td");
      name.append(el("p", group.canonical_name || group.offers[0]?.raw_name || "Без названия", "product-name"), el("span", matchLabel(group), `badge ${group.match_type === "fuzzy" ? "fuzzy" : ""}`));
      if (needsMatchReview(group)) name.append(el("span", "Требует проверки", "badge fuzzy review-badge"));
      const toggle = el("button", "Проверить сопоставление", "text-button match-details-toggle");
      toggle.type = "button";
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-controls", `match-details-${index}`);
      name.append(toggle); row.append(name);
      for (const doc of result.documents) {
        const offer = group.offers.find((item) => item.document_id === doc.id);
        const best = offer && group.cheapest_document_id === doc.id && offerPrice(offer) != null;
        const cell = el("td", null, best ? "best" : "");
        if (!offer) cell.append(el("p", "—", "price"), el("p", "Нет предложения", "offer-meta"));
        else {
          cell.append(el("p", numberText(offerPrice(offer), doc.currency), "price"));
          cell.append(el("p", priceBasis(offer), "offer-meta"));
          cell.append(el("p", `Количество: ${numberText(offer.quantity)}${offer.unit ? " · " + offer.unit : ""}`, "offer-meta"));
          if (offer.sku) cell.append(el("p", `Арт. ${offer.sku}`, "offer-meta"));
          if (best) cell.append(el("span", "Лучшая из известных цен", "badge"));
        }
        row.append(cell);
      }
      const diff = el("td", null, "difference");
      const participating = result.documents.filter((doc) => group.offers.some((offer) => offer.document_id === doc.id));
      const currencies = [...new Set(participating.map((doc) => code(doc.currency)))];
      const currency = currencies.length === 1 ? currencies[0] : "";
      diff.append(el("p", numberText(group.absolute_price_difference, currency), "price"));
      if (group.percentage_price_difference != null) diff.append(el("p", `${numberText(group.percentage_price_difference)} %`));
      const winner = result.documents.find((doc) => doc.id === group.cheapest_document_id);
      if (winner) diff.append(el("p", `Дешевле: ${supplier(winner)}`, "offer-meta"));
      else diff.append(el("p", "Единственный лидер не определён", "offer-meta"));
      row.append(diff);
      const detailsRow = el("tr", null, "match-details-row");
      detailsRow.id = `match-details-${index}`;
      detailsRow.hidden = true;
      const detailsCell = el("td"); detailsCell.colSpan = result.documents.length + 2;
      detailsRow.append(detailsCell);
      let rendered = false;
      toggle.addEventListener("click", () => {
        if (!rendered) { detailsCell.append(renderOfferDetails(group, result)); rendered = true; }
        detailsRow.hidden = !detailsRow.hidden;
        toggle.setAttribute("aria-expanded", String(!detailsRow.hidden));
        toggle.textContent = detailsRow.hidden ? "Проверить сопоставление" : "Скрыть детали";
      });
      rowPairs.push({ row, detailsRow, toggle, review: needsMatchReview(group) });
      body.append(row, detailsRow);
    }
    const applyFilter = () => {
      let shown = 0;
      for (const pair of rowPairs) {
        pair.row.hidden = filter.checked && !pair.review;
        pair.detailsRow.hidden = pair.row.hidden || pair.toggle.getAttribute("aria-expanded") !== "true";
        if (!pair.row.hidden) shown++;
      }
      visibleCount.textContent = shown ? `Показано позиций: ${shown} из ${rowPairs.length}` : "Позиций, требующих проверки, нет.";
    };
    filter.addEventListener("change", applyFilter);
    applyFilter();
    table.append(body); scroll.append(table); target.append(scroll);
  }

  function renderUnmatchedItems(result) {
    const target = $("unmatched-items"); target.replaceChildren();
    if (!result.unmatched_items.length) { target.append(el("p", "Несопоставленных позиций нет.", "empty-state")); return; }
    for (const doc of result.documents) {
      const offers = result.unmatched_items.filter((offer) => offer.document_id === doc.id);
      if (!offers.length) continue;
      const section = el("div", null, "unmatched-group"); section.append(el("h4", supplier(doc)));
      const list = el("ul", null, "unmatched-list");
      for (const offer of offers) {
        const row = el("li"); const info = el("div");
        info.append(el("p", offer.raw_name || offer.normalized_name || "Без названия", "product-name"));
        info.append(el("p", `Арт. ${offer.sku || "—"} · Количество: ${numberText(offer.quantity)}${offer.unit ? " · " + offer.unit : ""}`, "offer-meta"));
        row.append(info, el("span", numberText(offerPrice(offer), doc.currency), "price")); list.append(row);
      }
      section.append(list); target.append(section);
    }
  }

  function renderResults() {
    const result = state.comparisonResult;
    if (!result) return;
    $("result-summary").textContent = `Поставщиков: ${result.documents.length} · Совпавших позиций: ${result.matched_items.length} · Несопоставленных: ${result.unmatched_items.length}`;
    $("result-title").textContent = resultNeedsReview(result) ? "Обработка завершена — требуется проверка" : "Сравнение готово";
    renderWarnings(result.warnings, $("warnings"));
    renderDocuments(result); renderMatchedItems(result); renderUnmatchedItems(result);
    $("results").hidden = false;
    document.body.classList.add("has-results");
    $("result-title").focus({ preventScroll: true });
    $("result-title").scrollIntoView({ block: "start" });
  }

  function errorMessage(status, body) {
    const detail = typeof body?.detail === "string" ? body.detail : "";
    if (status === 413) return "Файл превышает допустимый размер 25 MiB или превышен общий размер запроса.";
    if (status === 415) return "Поддерживаются XLSX, DOCX и PDF с текстовым слоем.";
    if (status === 422 && /OCR|извлекаемого текста/i.test(detail)) return "PDF не содержит доступного текста. Сканированные документы пока не поддерживаются.";
    if (status === 400) return "Проверьте имена файлов и выберите документы заново.";
    if (status === 422) return "Не удалось обработать предложения. Выберите 2–5 корректных файлов; проверьте, что они открываются и не защищены паролем.";
    return "Не удалось выполнить сравнение. Попробуйте ещё раз чуть позже.";
  }

  async function submitComparison(event) {
    event.preventDefault();
    if (state.loading || state.exporting) return;
    if (state.selectedFiles.length < 2 || state.selectedFiles.length > 5) return showError("Выберите от 2 до 5 файлов для сравнения.");
    clearResult(); showError(); state.loading = true; renderFiles();
    $("status").textContent = "Анализируем предложения… Это может занять некоторое время.";
    const data = new FormData();
    for (const file of state.selectedFiles) data.append("files", file, file.name);
    try {
      const response = await fetch("/api/v1/comparisons/files", { method: "POST", body: data });
      const body = await response.json().catch(() => null);
      if (!response.ok) { showError(errorMessage(response.status, body)); return; }
      if (!body || !Array.isArray(body.documents) || !Array.isArray(body.matched_items) || !Array.isArray(body.unmatched_items)) {
        showError("Получен неполный результат. Повторите сравнение."); return;
      }
      state.comparisonResult = body;
      renderResults();
    } catch {
      showError("Не удалось завершить запрос. Проверьте подключение и попробуйте снова.");
    } finally {
      state.loading = false; renderFiles();
      $("status").textContent = state.comparisonResult ? (resultNeedsReview(state.comparisonResult) ? "Обработка завершена — требуется проверка." : "Сравнение готово.") : "Обработка не завершена. Можно повторить запрос.";
    }
  }

  async function downloadExcel() {
    if (!state.comparisonResult || state.exporting || state.loading) return;
    state.exporting = true;
    const button = $("export-button");
    button.disabled = true;
    button.textContent = "Готовим Excel…";
    $("export-error").hidden = true;
    $("export-status").textContent = "Готовим Excel…";
    renderFiles();
    try {
      const response = await fetch("/api/v1/comparisons/export.xlsx", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state.comparisonResult)
      });
      if (!response.ok) throw new Error("Export failed");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = el("a");
      link.href = url;
      link.download = "kp-compare-result.xlsx";
      document.body.append(link);
      try { link.click(); }
      finally {
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      $("export-status").textContent = "Excel готов. Файл передан браузеру для скачивания.";
    } catch {
      $("export-error").textContent = "Не удалось скачать Excel. Повторите попытку; результат сравнения сохранён на странице.";
      $("export-error").hidden = false;
      $("export-status").textContent = "";
    } finally {
      state.exporting = false;
      button.disabled = false;
      button.textContent = "Скачать Excel";
      renderFiles();
    }
  }

  function reset() {
    if (state.loading || state.exporting) return;
    state.selectedFiles = []; $("file-input").value = "";
    clearResult(); showError(); renderFiles(); $("pick-files").focus();
  }

  $("pick-files").addEventListener("click", () => $("file-input").click());
  $("file-input").addEventListener("change", (event) => { addFiles(event.target.files); event.target.value = ""; });
  $("clear-files").addEventListener("click", reset);
  $("export-button").addEventListener("click", downloadExcel);
  $("reset-button").addEventListener("click", reset);
  $("upload-form").addEventListener("submit", submitComparison);
  let dragDepth = 0;
  const zone = $("dropzone");
  zone.addEventListener("dragenter", (event) => { event.preventDefault(); if (!state.loading) { dragDepth++; zone.classList.add("dragging"); } });
  zone.addEventListener("dragover", (event) => { event.preventDefault(); event.dataTransfer.dropEffect = state.loading ? "none" : "copy"; });
  zone.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) zone.classList.remove("dragging"); });
  zone.addEventListener("drop", (event) => { event.preventDefault(); dragDepth = 0; zone.classList.remove("dragging"); addFiles(event.dataTransfer.files); });
  // Prevent a missed drop from navigating away and opening a local file.
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());
  renderFiles();
})();
