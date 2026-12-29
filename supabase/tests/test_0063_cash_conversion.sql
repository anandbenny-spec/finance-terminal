-- 0063: the cash conversion catalogue rows, and that a visitor reads one like any other metric. Rolled back.
begin;
select case when count(*) = 10 and count(*) filter (where label_kind = 'derived') = 10
            then 'PASS ' else 'FAIL ' end || 'ten cash conversion rows, all labelled derived'
  from equity.metric where key in ('cash_conversion','cash_conversion_5y','cfo_5y','pat_5y','cfo_addback',
                                   'cfo_addback_5y','cfo_remainder','cfo_remainder_5y','receivables_change',
                                   'inventories_change');
select case when count(*) = 2 then 'PASS ' else 'FAIL ' end || 'the two ratios are fractions'
  from equity.metric where key in ('cash_conversion','cash_conversion_5y') and unit = 'fraction';
rollback;
