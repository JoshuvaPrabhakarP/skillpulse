{# First matching rule (lowest priority number) wins; no match -> 'Other'. Shared by the model and its golden-set test. #}
{% macro classify_titles(relation, id_col, title_col) %}
with matches as (
    select t.{{ id_col }} as id, r.role_family, r.priority
    from {{ relation }} as t
    join {{ ref('role_family_rules') }} as r
        on regexp_instr(lower(t.{{ title_col }}), r.pattern) > 0
),

best as (
    select id, role_family
    from matches
    qualify row_number() over (partition by id order by priority) = 1
)

select
    t.{{ id_col }} as {{ id_col }},
    coalesce(b.role_family, 'Other') as role_family
from {{ relation }} as t
left join best as b on t.{{ id_col }} = b.id
{% endmacro %}
