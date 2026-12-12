# Which procedure applied on the transaction date?

Una misma noche de hotel tiene un límite de 90 € el 30 de septiembre y de 120 € el 1 de octubre. La última versión ya estaba publicada en septiembre. Elegirla antes de tiempo cambiaría el importe sin que la cita fuese inventada.

This standalone experiment isolates the retrieval and version-selection step of a Spanish internal assistant. No real employer, customer data or reimbursement terms are involved.

## Reproduce

From this directory, Python 3.11+ and SQLite with FTS5 are sufficient for the deterministic runs.

```sh
python -m unittest -v
python evaluate.py
```

For fresh model inference, start Ollama on loopback and run the following.

```sh
ollama pull qwen2.5:1.5b
python evaluate.py --live
```

[Spanish questions and reference decisions](cases.csv) · [Scope and boundary controls](controls.csv) · [Synthetic policy catalogue](policies.csv) · [GitHub Actions](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/workflows/dated-policies.yml)

## Experimental design

- Eight topics, four Spanish requests per topic. Each of the 32 cases has two approved versions after organisation and role filtering. Four require review because the validity intervals leave a gap or overlap. Eight extra controls are scored separately.
- A closed vocabulary in SQLite FTS5 matches a topic. The concept aliases are curated. No semantic search quality or free-form answer quality is measured.
- **Latest publication** picks the newest approved document available to the role in the snapshot. **Qwen** sees both scoped versions in seeded shuffled order. It may return either reference or REVIEW under a constrained JSON schema. The same Spanish instruction is used for every request. **SQL** checks the transaction date against the interval including the first day and excluding the final boundary. When exactly one document qualifies, it returns the citation and approved excerpt. Otherwise it withholds both.
- A decision is counted as correct only for an exact match to the expected reference or a required abstention. The SQL branch never delegates a date comparison to the language model. The live comparison is run separately for evaluation.

## Scope

The dates and intervals are deliberately constructed regression examples. The intended question is which approved version applies retrospectively under a fixed catalogue snapshot. Reconstructing what was known at another point in time would require a second timeline for publication and withdrawal. Real deployments also need a trusted identity provider, an authoritative transaction date from the ERP, an approved document lifecycle, and a review owner. The exercise issues no payments, authorizations or legal determinations.
