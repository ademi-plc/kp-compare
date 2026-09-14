"""Presentation of an existing comparison; no parsing or price calculations."""
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.comparison.models import ComparisonResult

MIME_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NUMBER_FORMAT = '#,##0.00'
GREEN = PatternFill('solid', fgColor='EDF6EE')
WARNING_TEXT = {
    'no_items_extracted': 'Файл прочитан, но товарные позиции не удалось уверенно извлечь.',
    'some_items_missing_unit_price': 'Для части позиций не удалось определить цену за единицу.',
    'pdf_pages_without_text': 'В PDF есть страницы без доступного текстового слоя. Данные с них могли не попасть в сравнение.',

    'price_basis_unknown': 'База цены по НДС не подтверждена. Победитель не определён; проверьте предложения.',
    'price_basis_mismatch': 'Цены с НДС и без НДС несопоставимы. Победитель не определён.',
    'exact_sku_spec_conflict': 'Одинаковый артикул, но характеристики или единицы различаются. Позиции не объединены; требуется проверка.',
    'exact_name_spec_conflict': 'Одинаковое название, но характеристики или единицы различаются. Позиции не объединены; требуется проверка.',

    'document_item_sets_differ': 'В предложениях различается набор товаров.',
    'document_totals_not_comparable': 'Общие суммы КП нельзя напрямую сравнивать.',
    'document_quantities_not_comparable': 'Количество товаров различается или не указано. Итоги могут быть несопоставимы.',
    'currencies_differ': 'В предложениях используются разные валюты.',
    'currency_missing': 'Для части предложений не определена валюта.',
    'units_differ': 'У поставщиков различаются единицы измерения.',
    'unit_missing': 'Для части предложений не указана единица измерения.',
    'unit_price_missing': 'Для части предложений отсутствует цена за единицу. Сравнены только известные цены.',
    'fuzzy_match_used': 'Позиции сопоставлены по похожему названию — рекомендуется проверить.',
    'ambiguous_fuzzy_candidates': 'Некоторые похожие позиции не сопоставлены из-за неоднозначности.',
    'ambiguous_exact_candidates': 'Найдены неоднозначные повторы артикулов или названий. Проверьте позиции.',
    'vendor_name_missing': 'Название части поставщиков не определено; показаны имена файлов.',
    'invalid_unit_price': 'Обнаружена некорректная цена за единицу. Она не использована для сравнения.',
    'invalid_document_total': 'Обнаружена некорректная итоговая сумма документа.',
    'document_total_missing': 'Не все поставщики указали итог. Сравнены только известные суммы.',
    'price_difference_out_of_range': 'Разницу цен не удалось надёжно рассчитать. Проверьте исходные значения.',
}


def safe_excel_text(value: str) -> str:
    """Remove XML control characters; cells are explicitly stored as strings below."""
    return ILLEGAL_CHARACTERS_RE.sub('', value)


def _row(sheet, values):
    row_number = sheet.max_row + 1 if sheet.cell(1, 1).value is not None else 1
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row_number, column)
        if isinstance(value, Decimal):
            # Excel retains only 15 significant digits and has a limited exponent range.
            # Preserve exceptional values as text instead of silently losing precision.
            digits = len(value.as_tuple().digits)
            if value.is_finite() and digits <= 15 and (value.is_zero() or -307 <= value.adjusted() <= 307):
                cell.value = float(value)  # XLSX boundary only; never used for calculations.
                cell.number_format = NUMBER_FORMAT
                continue
            value = str(value)
        if isinstance(value, str):
            cell.value = safe_excel_text(value)
            cell.data_type = 's'  # Also neutralizes =, +, -, @, including leading whitespace.
        else:
            cell.value = value
    return row_number


def _style(sheet, header, widths, header_rows=1):
    last_header = header + header_rows - 1
    sheet.freeze_panes = f'C{last_header + 1}'
    sheet.auto_filter.ref = f'A{last_header}:{get_column_letter(sheet.max_column)}{sheet.max_row}'
    sheet.sheet_view.showGridLines = False
    sheet.print_title_rows = f'{header}:{last_header}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for row in sheet.iter_rows(min_row=header):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)
            cell.border = Border(bottom=Side(style='hair', color='DFE5DE'))
            if cell.row <= last_header:
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='205C47')
                if header_rows > 1:
                    cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    sheet.row_dimensions[header].height = 44


def _common_value(offers, field):
    values = [getattr(offer, field) for offer in offers]
    known = {value for value in values if value is not None and value != ''}
    if len(known) > 1:
        return 'различаются'
    if not known:
        return None
    return next(iter(known))


def _match_label(group):
    label = {'exact_sku': 'По артикулу', 'exact_name': 'По названию', 'fuzzy': 'Похожее название'}[group.match_type]
    return label + (f' ({group.confidence:.0%})' if group.match_type == 'fuzzy' else '')


def build_comparison_workbook(result: ComparisonResult) -> BytesIO:
    workbook = Workbook()
    comparison = workbook.active
    comparison.title = 'Сравнение'
    documents = {doc.id: doc for doc in result.documents}
    names = {doc.id: doc.vendor_name or doc.source_file or doc.id for doc in result.documents}
    _row(comparison, ['KP Compare — сравнение коммерческих предложений'])
    comparison['A1'].font = Font(size=16, bold=True, color='205C47')
    _row(comparison, ['Количество поставщиков', None, len(result.documents)])
    _row(comparison, ['Количество сопоставленных позиций', None, len(result.matched_items)])
    _row(comparison, ['Количество несопоставленных позиций', None, len(result.unmatched_items)])
    _row(comparison, ['Лучшая цена — среди известных; разница цен не является итоговой экономией закупки.'])
    headers = ['Товар', 'Артикул', 'Ед.', 'Кол-во']
    headers.extend(f'{names[doc.id]}\n({doc.currency or "валюта не указана"})' for doc in result.documents)
    headers.extend(['Лучшая цена', 'Лучший поставщик', 'Разница цен', 'Разница, %', 'Сопоставление'])
    _row(comparison, headers)
    for group in result.matched_items:
        values = [group.canonical_name or next((o.raw_name for o in group.offers if o.raw_name), None)]
        values.extend(_common_value(group.offers, field) for field in ('sku', 'unit', 'quantity'))
        offers = {offer.document_id: offer for offer in group.offers}
        for doc in result.documents:
            offer = offers.get(doc.id)
            values.append(offer.display_price if offer else None)
        values.extend([group.lowest_unit_price, group.cheapest_vendor_name or names.get(group.cheapest_document_id),
                       group.absolute_price_difference, group.percentage_price_difference, _match_label(group)])
        row = _row(comparison, values)
        for index, doc in enumerate(result.documents):
            if doc.id == group.cheapest_document_id:
                comparison.cell(row, 5 + index).fill = GREEN
        # Percent points, e.g. 5.04, deliberately NOT Excel's percentage fraction.
        comparison.cell(row, len(headers) - 1).number_format = '0.00'
    _style(comparison, 6, [34, 16, 9, 12] + [16] * len(result.documents) + [16, 26, 16, 14, 22])
    comparison.freeze_panes = 'E7'
    for cell in comparison[6]:
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    # Merges are confined to the report title and summary.
    title_end = len(headers)
    for row in (1, 5):
        comparison.merge_cells(start_row=row, start_column=1, end_row=row, end_column=title_end)
        comparison.cell(row, 1).alignment = Alignment(vertical='center', wrap_text=True)
    comparison.row_dimensions[1].height = 36
    comparison.row_dimensions[5].height = 30
    comparison['A5'].font = Font(size=10, italic=True, color='69746E')
    for row in (2, 3, 4):
        comparison.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        comparison.cell(row, 1).font = Font(size=11, color='69746E')
        comparison.cell(row, 1).alignment = Alignment(vertical='center')
        comparison.cell(row, 3).font = Font(bold=True, color='205C47')
        comparison.cell(row, 3).alignment = Alignment(horizontal='center', vertical='center')
        comparison.row_dimensions[row].height = 21
    comparison.row_dimensions[6].height = 72

    suppliers = workbook.create_sheet('Поставщики')
    _row(suppliers, ['Поставщик', 'Файл', 'Валюта', 'Сумма без НДС', 'Сумма с НДС', 'Доставка',
                     'Срок поставки, дней', 'Условия поставки', 'Условия оплаты',
                     'Формат', 'Извлечено позиций', 'С ценой', 'Без цены', 'Статус обработки', 'Предупреждения обработки',
                     'Видимых листов просмотрено', 'Страниц всего', 'Страниц с текстом', 'Таблиц верхнего уровня'])
    for doc in result.documents:
        d = doc.diagnostics
        status = 'Диагностика недоступна' if d is None else ('Позиции не найдены' if d.items_extracted == 0 else 'Требуется проверка' if d.warning_codes else 'Обработано')
        metrics = [d.source_format, d.items_extracted, d.items_with_unit_price, d.items_without_unit_price, status,
                   '\n'.join(WARNING_TEXT.get(w, 'Есть дополнительное замечание к обработке. Проверьте файл.') for w in d.warning_codes),
                   d.sheets_scanned, d.pages_total, d.pages_with_text, d.tables_seen] if d else [None]*4 + [status] + [None]*5
        _row(suppliers, [names[doc.id], doc.source_file, doc.currency, doc.total_net, doc.total_gross,
                         doc.delivery_cost, doc.lead_time_days, doc.delivery_terms, doc.payment_terms] + metrics)
    _style(suppliers, 1, [28, 32, 14, 20, 20, 20, 18, 45, 45, 12, 16, 12, 12, 26, 65, 18, 14, 16, 18])

    details = workbook.create_sheet('Детали')
    _row(details, ['Товар / группа', 'Поставщик', 'Файл / Document ID', 'Артикул', 'Исходное наименование',
                   'Ед.', 'Количество', 'Цена за единицу', 'Сопоставление', 'Сходство названий (fuzzy)', 'Предупреждения', 'Валюта', 'База цены'])
    for index, group in enumerate(result.matched_items, 1):
        warning_text = '\n'.join(WARNING_TEXT.get(warning, 'Есть дополнительное замечание к данным. Проверьте исходные предложения.')
                                 for warning in group.warnings)
        for offer in group.offers:
            doc = documents.get(offer.document_id)
            row = _row(details, [f'{index}. {group.canonical_name or "Без названия"}',
                                 names.get(offer.document_id, offer.vendor_name), doc.source_file if doc else offer.document_id,
                                 offer.sku, offer.raw_name, offer.unit, offer.quantity, offer.display_price,
                                 _match_label(group), group.confidence if group.match_type == "fuzzy" else None, warning_text, doc.currency if doc else None,
                                 {'net': 'Без НДС', 'gross': 'С НДС', 'unknown': 'Неизвестна'}[offer.effective_price_basis]])
            details.cell(row, 10).number_format = '0%'
    _style(details, 1, [34, 28, 32, 18, 40, 10, 14, 18, 24, 14, 55, 14, 18])
    details.freeze_panes = 'A2'

    unmatched = workbook.create_sheet('Несопоставленные')
    _row(unmatched, ['Поставщик', 'Файл / Document ID', 'Артикул', 'Наименование', 'Ед.',
                     'Количество', 'Цена за единицу', 'Сумма без НДС', 'Валюта'])
    for offer in result.unmatched_items:
        doc = documents.get(offer.document_id)
        _row(unmatched, [names.get(offer.document_id, offer.vendor_name), doc.source_file if doc else offer.document_id,
                         offer.sku, offer.raw_name or offer.normalized_name, offer.unit, offer.quantity,
                         offer.display_price, offer.total_net, doc.currency if doc else None])
    _style(unmatched, 1, [28, 32, 20, 45, 12, 18, 20, 20, 14])

    notes = [('Всё сравнение', warning) for warning in result.warnings]
    for index, group in enumerate(result.matched_items, 1):
        notes.extend([(f'Позиция {index}: {group.canonical_name or "Без названия"}', warning) for warning in group.warnings])
    if notes:
        warnings = workbook.create_sheet('Предупреждения')
        _row(warnings, ['Относится к', 'Предупреждение'])
        for source, warning in notes:
            _row(warnings, [source, WARNING_TEXT.get(warning, 'Есть дополнительное замечание к данным. Проверьте исходные предложения.')])
        _style(warnings, 1, [45, 100])
    output = BytesIO()
    try:
        workbook.save(output)
    finally:
        workbook.close()
    output.seek(0)
    return output
