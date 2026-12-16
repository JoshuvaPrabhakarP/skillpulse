-- Fails (returns rows) for any golden title the rules classify differently than expected.
with predicted as (
    {{ classify_titles(ref('role_family_golden'), 'golden_id', 'title') }}
)

select g.title, g.expected_family, p.role_family as predicted_family
from {{ ref('role_family_golden') }} as g
inner join predicted as p on g.golden_id = p.golden_id
where p.role_family <> g.expected_family
