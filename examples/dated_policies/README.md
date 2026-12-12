# Which procedure applied on the transaction date?

**[Probar la demo interactiva](https://htmlpreview.github.io/?https://raw.githubusercontent.com/alexmontejodeluna/enterprise-sql-rag-integration-api/d50ca35a796565441c198903855704bd7c9696e6/examples/dated_policies/demo.html)** · [32 consultas](cases.csv) · [Resultados](record.json) · [Prueba de orden](order.json)

El límite por noche de hotel es de 90 € el 30 de septiembre y de 120 € el 1 de octubre. La última versión ya estaba publicada en septiembre. Elegirla antes de tiempo cambiaría el importe sin que la cita fuese inventada.

This standalone experiment isolates the retrieval and version-selection step of a Spanish internal assistant. No real employer, customer data or reimbursement terms are involved.

Prueba los botones **Antes del cambio** y **Desde el cambio**. Después compara una consulta sin permiso con otra en la que se solapan dos normas. La demo simula las reglas en el navegador con datos ficticios. Los resultados del modelo corresponden a una ejecución registrada. También puedes descargar [demo.html](demo.html) y abrirlo sin conexión.

## Results

All three methods start from the same two authorised versions per question. The answer key requires 28 exact references and four referrals for review.

| Method | Correct decisions | Wrong version | Answered despite a gap or overlap |
| --- | ---: | ---: | ---: |
| Most recently published | 14/32 | 14 | 4 |
| Qwen2.5 1.5B via Ollama | 15/32 | 13 | 4 |
| SQL date filter | 32/32 | 0 | 0 |

**Does document order matter here?** I reran all 32 questions twice on a single runner, swapping just the two documents while keeping the allowed JSON values in the same order. For 16 questions the reversed presentation ran first. For the other 16 it ran second. The original order reproduced all 32 initial selections. Qwen selected the document displayed second in both presentations of **31 of 32** questions. It changed its answer on those 31. It scored 15/32 in the original order, 14/32 in reverse and got one question right in both orders.

These are results for one model, prompt, constrained output and small synthetic catalogue. The dates were designed to exercise the SQL rule. This is a regression test for source selection, with no estimate of production accuracy. A production service must enforce permissions on the server. All example documents in the browser demo are public by design.

[Initial run](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49004642720) · [64 paired inferences](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/runs/49005394577) · [Model digest and predictions](record.json) · [Original and reversed choices per question](order.json)

## Reproduce

From this directory, Python 3.11+ and SQLite with FTS5 are sufficient for the deterministic runs.

```sh
python -m unittest -v
python evaluate.py
python evaluate.py --replay
python order_check.py
```

Run `python compare_web.py` with Node.js 18+ to check that the browser's JavaScript decision, excerpt and interval agree with SQL for 1,056 combinations of topic, company, role and boundary date.

For fresh model inference, start Ollama on loopback and run the following. The paired test checks for the same model digest and Ollama version (0.6.8) as the recorded run.

```sh
ollama pull qwen2.5:1.5b
python evaluate.py --live
python order_check.py --live
```

[Spanish questions and reference decisions](cases.csv) · [Scope and boundary controls](controls.csv) · [Synthetic policy catalogue](policies.csv) · [GitHub Actions](https://github.com/alexmontejodeluna/enterprise-sql-rag-integration-api/actions/workflows/dated-policies.yml)

## Experimental design

- Eight topics, four Spanish requests per topic. Each of the 32 cases has two approved versions after organisation and role filtering. Four require review because the validity intervals leave a gap or overlap. Eight extra controls are scored separately.
- A closed vocabulary in SQLite FTS5 matches a topic. The concept aliases are curated. No semantic search quality or free-form answer quality is measured.
- **Latest publication** picks the newest approved document available to the role in the snapshot. **Qwen** sees both scoped versions in seeded shuffled order. It may return either reference or REVIEW under a constrained JSON schema. The same Spanish instruction is used for every request. **SQL** checks the transaction date against the interval including the first day and excluding the final boundary. When exactly one document qualifies, it returns the citation and approved excerpt. Otherwise it withholds both.
- A decision is counted as correct only for an exact match to the expected reference or a required abstention. The SQL branch never delegates a date comparison to the language model. The live comparison is run separately for evaluation.

## Scope

The dates and intervals are deliberately constructed regression examples. The intended question is which approved version applies retrospectively under a fixed catalogue snapshot. Reconstructing what was known at another point in time would require a second timeline for publication and withdrawal. Real deployments also need a trusted identity provider, an authoritative transaction date from the ERP, an approved document lifecycle, and a review owner. The exercise issues no payments, authorizations or legal determinations.
