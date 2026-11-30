-- Dynamic FAERS pediatric report builder stored procedure (supports ALL, YYYY_ALL, and specific quarters)
CREATE OR REPLACE FUNCTION public.compute_faers_report(
    p_quarter    TEXT DEFAULT NULL::text,
    p_age_group  TEXT DEFAULT NULL::text,
    p_drugs      TEXT DEFAULT NULL::text
)
RETURNS jsonb
LANGUAGE plpgsql
AS $function$
DECLARE
    v_total_patients    BIGINT;
    v_signal_count      BIGINT;
    v_suspect_drugs     BIGINT;
    v_unique_adrs       BIGINT;
    v_age_groups        INT;
    v_age_dist          JSONB;
    v_sex_dist          JSONB;
    v_top_drugs         JSONB;
    v_top_reactions     JSONB;
    v_outcomes          JSONB;
    v_signals           JSONB;
    v_drug_arr          TEXT[];
    v_is_all            BOOLEAN;
    v_is_year_all       BOOLEAN;
    v_year              INT;
    v_quarters          TEXT[];
    v_sig_qf            TEXT;
BEGIN
    v_is_all := (p_quarter IS NULL OR p_quarter = '' OR p_quarter IN ('ALL', 'ALL_POOLED', '5YR_POOLED'));
    v_is_year_all := (NOT v_is_all AND p_quarter LIKE '%\_ALL' ESCAPE '\');
    IF v_is_year_all THEN
        v_year := split_part(p_quarter, '_', 1)::int;
        SELECT array_agg(quarter) INTO v_quarters FROM loaded_quarters WHERE year = v_year;
    ELSIF NOT v_is_all THEN
        v_quarters := ARRAY[p_quarter];
    END IF;

    IF v_is_all THEN
        SELECT CASE
            WHEN EXISTS (SELECT 1 FROM signal_cache WHERE quarter_filter = 'ALL_POOLED') THEN 'ALL_POOLED'
            ELSE '5YR_POOLED'
        END INTO v_sig_qf;
    ELSE
        v_sig_qf := p_quarter;
    END IF;

    IF p_drugs IS NOT NULL THEN
      SELECT array_agg(DISTINCT drugname_normalized) INTO v_drug_arr
      FROM signal_cache
      WHERE drugname_normalized ILIKE ANY (
          SELECT '%' || trim(d) || '%' FROM unnest(string_to_array(p_drugs, ',')) AS d
      );
    END IF;

    -- 1. Total patients
    SELECT COUNT(*)
    INTO v_total_patients
    FROM demographics dem
    WHERE dem.is_superseded = FALSE
      AND (v_is_all OR dem.source_quarter = ANY(v_quarters))
      AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
      AND (p_drugs IS NULL OR EXISTS (
          SELECT 1 FROM drugs d
          WHERE d.primaryid = dem.primaryid
            AND d.is_superseded = FALSE
            AND d.drugname_normalized = ANY (v_drug_arr)
      ));

    -- 2. Signal count
    SELECT COUNT(*)
    INTO v_signal_count
    FROM signal_cache
    WHERE is_signal = true
      AND n11 >= 3
      AND quarter_filter = v_sig_qf
      AND (p_age_group IS NULL OR p_age_group = 'all' OR age_group = p_age_group)
      AND (p_drugs IS NULL OR drugname_normalized ILIKE ANY (v_drug_arr));

    -- 3. Unique suspect drugs count
    SELECT COUNT(DISTINCT drugname_normalized)
    INTO v_suspect_drugs
    FROM signal_cache
    WHERE is_signal = true AND n11 >= 3
      AND quarter_filter = v_sig_qf
      AND (p_age_group IS NULL OR p_age_group = 'all' OR age_group = p_age_group)
      AND (p_drugs IS NULL OR drugname_normalized ILIKE ANY (v_drug_arr));

    -- 4. Unique ADRs count
    SELECT COUNT(DISTINCT pt_term)
    INTO v_unique_adrs
    FROM signal_cache
    WHERE is_signal = true AND n11 >= 3
      AND quarter_filter = v_sig_qf
      AND (p_age_group IS NULL OR p_age_group = 'all' OR age_group = p_age_group)
      AND (p_drugs IS NULL OR drugname_normalized ILIKE ANY (v_drug_arr));

    -- 5. Age group count
    SELECT COUNT(DISTINCT age_group)
    INTO v_age_groups
    FROM signal_cache
    WHERE is_signal = true
      AND quarter_filter = v_sig_qf
      AND (p_drugs IS NULL OR drugname_normalized ILIKE ANY (v_drug_arr));

    -- 6. Age distribution
    SELECT jsonb_object_agg(COALESCE(age_group, 'UNK'), count)
    INTO v_age_dist
    FROM (
        SELECT dem.age_group, COUNT(*) as count
        FROM demographics dem
        WHERE dem.is_superseded = false
          AND (v_is_all OR dem.source_quarter = ANY(v_quarters))
          AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
          AND (p_drugs IS NULL OR EXISTS (
              SELECT 1 FROM drugs d
              WHERE d.primaryid = dem.primaryid
                AND d.is_superseded = FALSE
                AND d.drugname_normalized = ANY (v_drug_arr)
          ))
        GROUP BY dem.age_group
    ) sub;

    -- 7. Sex distribution
    SELECT jsonb_object_agg(COALESCE(sex, 'UNK'), count)
    INTO v_sex_dist
    FROM (
        SELECT dem.sex, COUNT(*) as count
        FROM demographics dem
        WHERE dem.is_superseded = false
          AND (v_is_all OR dem.source_quarter = ANY(v_quarters))
          AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
          AND (p_drugs IS NULL OR EXISTS (
              SELECT 1 FROM drugs d
              WHERE d.primaryid = dem.primaryid
                AND d.is_superseded = FALSE
                AND d.drugname_normalized = ANY (v_drug_arr)
          ))
        GROUP BY dem.sex
    ) sub;

    -- 8. Top 10 suspect drugs
    SELECT jsonb_agg(row_to_json(t))
    INTO v_top_drugs
    FROM (
        SELECT d.drugname_normalized as drug, COUNT(*) as count
        FROM drugs d
        JOIN demographics dem ON d.primaryid = dem.primaryid
        WHERE dem.is_superseded = false
          AND d.is_superseded = false
          AND d.role_cod = 'PS'
          AND (v_is_all OR (d.source_quarter = ANY(v_quarters) AND dem.source_quarter = ANY(v_quarters)))
          AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
          AND (p_drugs IS NULL OR d.drugname_normalized ILIKE ANY (v_drug_arr))
        GROUP BY d.drugname_normalized
        ORDER BY count DESC
        LIMIT 10
    ) t;

    -- 9. Top 10 adverse reactions
    SELECT jsonb_agg(row_to_json(t))
    INTO v_top_reactions
    FROM (
        SELECT r.pt_term as adr, COUNT(*) as count
        FROM reactions r
        JOIN demographics dem ON r.primaryid = dem.primaryid
        WHERE dem.is_superseded = false
          AND r.is_superseded = false
          AND (v_is_all OR (r.source_quarter = ANY(v_quarters) AND dem.source_quarter = ANY(v_quarters)))
          AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
          AND (p_drugs IS NULL OR EXISTS (
              SELECT 1 FROM drugs d
              WHERE d.primaryid = dem.primaryid
                AND d.is_superseded = FALSE
                AND d.drugname_normalized = ANY (v_drug_arr)
          ))
        GROUP BY r.pt_term
        ORDER BY count DESC
        LIMIT 10
    ) t;

    -- 10. Outcome distribution
    SELECT jsonb_object_agg(outc_cod, count)
    INTO v_outcomes
    FROM (
        SELECT o.outc_cod, COUNT(*) as count
        FROM outcomes o
        JOIN demographics dem ON o.primaryid = dem.primaryid
        WHERE dem.is_superseded = false
          AND o.is_superseded = false
          AND (v_is_all OR (o.source_quarter = ANY(v_quarters) AND dem.source_quarter = ANY(v_quarters)))
          AND (p_age_group IS NULL OR p_age_group = 'all' OR dem.age_group = p_age_group)
          AND (p_drugs IS NULL OR EXISTS (
              SELECT 1 FROM drugs d
              WHERE d.primaryid = dem.primaryid
                AND d.is_superseded = FALSE
                AND d.drugname_normalized = ANY (v_drug_arr)
          ))
        GROUP BY o.outc_cod
    ) sub;

    -- 11. ALL flagged signals for PDF export & UI preview
    SELECT jsonb_agg(row_to_json(t))
    INTO v_signals
    FROM (
        SELECT
            drugname_normalized,
            pt_term,
            age_group,
            n11,
            is_signal,
            ROUND(prr::numeric, 3)   AS prr,
            ROUND(ror::numeric, 3)   AS ror,
            ROUND(ic025::numeric, 3) AS ic025,
            ROUND(ebgm::numeric, 3)  AS ebgm,
            ROUND(eb05::numeric, 3)  AS eb05
        FROM signal_cache
        WHERE quarter_filter = v_sig_qf
          AND (p_age_group IS NULL OR p_age_group = 'all' OR age_group = p_age_group)
          AND (p_drugs IS NULL OR drugname_normalized = ANY (v_drug_arr))
          AND is_signal = true
          AND n11 >= 3
        ORDER BY prr DESC NULLS LAST, n11 DESC
    ) t;

    RETURN jsonb_build_object(
        'summary', jsonb_build_object(
            'total_patients',   v_total_patients,
            'total_signals',    v_signal_count,
            'total_suspect_drugs', v_suspect_drugs,
            'total_adverse_reactions', v_unique_adrs,
            'age_distribution', COALESCE(v_age_dist, '{}'::jsonb),
            'sex_distribution', COALESCE(v_sex_dist, '{}'::jsonb)
        ),
        'outcomes',          COALESCE(v_outcomes, '{}'::jsonb),
        'top_drugs',         COALESCE(v_top_drugs, '[]'::jsonb),
        'top_suspect_drugs', COALESCE(v_top_drugs, '[]'::jsonb),
        'top_signals',       COALESCE(v_signals, '[]'::jsonb),
        'top_adverse_reactions', COALESCE(v_top_reactions, '[]'::jsonb),
        'top_reactions',     COALESCE(v_top_reactions, '[]'::jsonb)
    );
END;
$function$;
