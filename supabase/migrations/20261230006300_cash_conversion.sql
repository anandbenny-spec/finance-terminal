-- 0063: cash conversion (Brief §8, ideas row 6; Anand, 29 Dec 2026): ten new rows in the metric catalogue, so that
-- equity.metrics may write them. Cash from operations against profit for the period, by financial year and over five
-- years, for operating companies only (N/A for lenders, insurers and groups with a lending arm). No table, view, grant
-- or policy changes: api.company_metrics and semantic.company_metrics show the rows like any other metric.

insert into equity.metric (key, label, unit, basis_rule, label_kind, definition) values
  ('cash_conversion',    'Cash conversion',                  'fraction', 'consolidated; financial year', 'derived',
   'Cash flow from operations divided by profit for the period; held back when profit is zero or negative.'),
  ('cash_conversion_5y', 'Cash conversion, five years',      'fraction', 'consolidated; five financial years', 'derived',
   'Five years of cash flow from operations divided by five years of profit for the period.'),
  ('cfo_5y',             'Cash from operations, five years', 'inr',      'consolidated; five financial years', 'derived',
   'Sum of cash flow from operations over the latest five financial years.'),
  ('pat_5y',             'Profit, five years',               'inr',      'consolidated; five financial years', 'derived',
   'Sum of profit for the period over the latest five financial years.'),
  ('cfo_addback',        'Depreciation and finance costs',   'inr',      'consolidated; financial year', 'derived',
   'Depreciation and amortisation plus finance costs, as filed: costs in profit that are added back to reach cash.'),
  ('cfo_addback_5y',     'Depreciation and finance costs, five years', 'inr', 'consolidated; five financial years',
   'derived', 'Sum of depreciation, amortisation and finance costs over the latest five financial years.'),
  ('cfo_remainder',      'Working capital, tax and other',   'inr',      'consolidated; financial year', 'derived',
   'Cash flow from operations less profit, depreciation and finance costs: what is left over, from working capital, tax paid and other items.'),
  ('cfo_remainder_5y',   'Working capital, tax and other, five years', 'inr', 'consolidated; five financial years',
   'derived', 'Sum of the remainder over the latest five financial years.'),
  ('receivables_change', 'Rise in trade receivables',        'inr',      'consolidated; balance sheets', 'derived',
   'Trade receivables at the financial year end less those a year earlier.'),
  ('inventories_change', 'Rise in inventories',              'inr',      'consolidated; balance sheets', 'derived',
   'Inventories at the financial year end less those a year earlier.');
