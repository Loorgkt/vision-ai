# Образец реального вывода модели (не написан вручную)

Эти три файла созданы моделью `nvidia/nemotron-3.5-lightning` через HTTP API локального backend
(задача `agent_run`, смоук 2026-12-14, job `b86ed5fbc4a24c399689cdcdfb9f96b6`) по синтетической цели
«tiny Python function that formats a file size in human-readable units, plus a README and a JSON
metadata file». Это доказательство работы цикла, а не пример качества: код **не запускался**,
проверен только синтаксис.

Соответствие имён: `src__file_size.py` = `src/file_size.py`, `generated-README.md` = `README.md`,
`metadata.json` = `metadata.json`.
