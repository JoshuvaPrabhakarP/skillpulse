-- One role family per posting; the rules are in the role_family_rules seed.
{{ classify_titles(ref('stg_postings'), 'job_id', 'title') }}
