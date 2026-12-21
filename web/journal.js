/* VISION AI — Журнал проекта.
   Живой журнал цикла проекта поверх Background Job Engine: реальные события
   из job_events (фазы Autonomous Engineer + события планировщика), честные
   статусы этапов без выдуманного прогресса, итоговый отчёт из результата
   задачи и просмотр созданных файлов. Восстанавливается после перезагрузки. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var JOB_KEY = 'vision-journal-job';
  var currentJob = null;
  var timer = null;
  var seenEvents = 0;

  /* Requirement stage list, each mapped to REAL journal phases. */
  var STAGES = [
    { title: 'Запуск проекта', phases: ['start'] },
    { title: 'Анализ требований', phases: ['understand', 'memory', 'requirements'] },
    { title: 'Составление плана', phases: ['coordinator', 'knowledge', 'plan', 'replan'] },
    { title: 'Проектирование архитектуры', phases: ['architecture', 'design-review', 'design'] },
    { title: 'Создание структуры файлов', phases: ['plan-engine'], firstOnly: true },
    { title: 'Написание кода', phases: ['generate'] },
    { title: 'Установка и настройка зависимостей', phases: ['build'] },
    { title: 'Запуск проекта', phases: ['engine'] },
    { title: 'Выполнение тестов', phases: ['verify'] },
    { title: 'Обнаружение ошибок', phases: ['generate-error', 'diagnostics'], optional: true },
    { title: 'Исправление ошибок', phases: ['repair', 'fix'], optional: true },
    { title: 'Повторное тестирование', phases: ['verify-late'], optional: true },
    { title: 'Проверка результата', phases: ['quality', 'webcheck', 'integrity'] },
    { title: 'Завершение проекта', phases: ['finish'] }
  ];

  var PHASE_LABEL = {
    start: 'Запуск', understand: 'Анализ проекта', memory: 'Память проекта',
    requirements: 'Требования', architecture: 'Архитектура', 'design-review': 'Ревью дизайна',
    design: 'Диагностика дизайна', coordinator: 'Координатор', knowledge: 'База знаний',
    'plan-engine': 'План и выполнение', plan: 'Планирование', replan: 'Перепланирование',
    generate: 'Создание файлов', 'generate-error': 'Ошибка генерации', verify: 'Тесты',
    'verify-late': 'Повторные тесты', repair: 'Исправление', diagnostics: 'Диагностика',
    integrity: 'Целостность', quality: 'Проверки качества', engine: 'Движок/запуск',
    build: 'Сборка', webcheck: 'Проверка сайта', finish: 'Завершение'
  };

  function fmtTime(ts) {
    var d = new Date(ts * 1000);
    return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2);
  }

  function feedLine(e) {
    if (e.kind !== 'phase') {
      var life = {
        started: 'Задача запущена на сервере.', resumed: 'Задача возобновлена после паузы.',
        paused: 'Пауза: ' + ((e.data && e.data.reason) || 'временная ошибка') + '.',
        completed: 'Задача завершена.',
        done_with_errors: 'Задача завершена с ошибками — проект не создан успешно.',
        failed: 'Задача завершилась с ошибкой.',
        cancelled: 'Задача отменена.'
      };
      return life[e.kind] || (e.kind + ': ' + JSON.stringify(e.data || ''));
    }
    var d = e.data || {};
    var label = PHASE_LABEL[d.phase] || d.phase;
    if (d.started) return 'Этап «' + d.detail + '»…';
    if (d.phase === 'plan') return 'Создан план из ' + (d.tasks || '?') + ' задач.';
    if (d.phase === 'generate') return 'Созданы файлы: ' + ((d.files || []).join(', ') || d.task || '') + '.';
    if (d.phase === 'verify') return 'Тесты (' + d.task + '): ' + (d.ok ? 'пройдены.' : 'ПРОВАЛ — ' + String(d.detail || '').slice(0, 90));
    if (d.phase === 'verify-late') return 'Повторные тесты (' + d.task + '): ' + (d.ok ? 'пройдены.' : 'провалены.');
    if (d.phase === 'generate-error') return 'Обнаружена ошибка генерации (' + d.task + '): ' + String(d.error || '').slice(0, 90);
    if (d.phase === 'repair') return 'Исправление задачи ' + d.task + '.';
    if (d.phase === 'checkpoint-restored') return 'Прогресс восстановлен из контрольной точки: задач ' + (d.tasks || '?') + ', готово ' + (d.done || 0) + '.';
    if (d.phase === 'replan') return 'План пересмотрен (' + (d.tasks || '?') + ' задач).';
    if (d.phase === 'checkpoint') return d.ok === false ? 'ОШИБКА сохранения чекпоинта: ' + (d.error || '') : 'Чекпоинт сохранён.';
    var info = d.detail || [d.task, d.error, d.files && d.files.join(', ')].filter(Boolean).join(' ');
    return label + ': ' + (info || 'выполнено') + (d.ok === false ? ' [ошибка]' : '');
  }

  function stageState(stage, events, jobDone) {
    var matched = events.filter(function (e) {
      return e.kind === 'phase' && stage.phases.indexOf((e.data || {}).phase) >= 0;
    });
    if (!matched.length) {
      return jobDone ? (stage.optional ? { s: '—', c: 'skip' } : { s: 'не выполнялось', c: 'skip' })
                     : { s: 'ожидает', c: 'wait' };
    }
    if (stage.firstOnly) matched = matched.slice(0, 1);
    var running = matched.some(function (e) { return (e.data || {}).started; }) &&
                  !matched.some(function (e) { return !(e.data || {}).started; });
    var failed = matched.some(function (e) {
      var d = e.data || {};
      return d.ok === false || (e.kind === 'phase' && /ошибка|failed/i.test(String(d.detail || '')));
    });
    if (failed) return { s: 'ошибка', c: 'err' };
    if (running) return { s: 'выполняется', c: 'run' };
    return { s: 'завершён', c: 'ok' };
  }

  function renderStages(events, jobDone) {
    var list = $('pjStages');
    list.innerHTML = '';
    var doneCount = 0;
    STAGES.forEach(function (stage) {
      var st = stageState(stage, events, jobDone);
      if (st.c === 'ok') doneCount++;
      var li = document.createElement('li');
      li.className = 'stage-row ' + st.c;
      li.innerHTML = '<span class="stage-dot"></span><span class="stage-title"></span><span class="stage-state"></span>';
      li.querySelector('.stage-title').textContent = stage.title;
      li.querySelector('.stage-state').textContent = st.s;
      list.appendChild(li);
    });
    $('pjProgress').textContent = 'Завершено этапов: ' + doneCount + ' из ' + STAGES.length;
  }

  function renderFeed(events) {
    var list = $('pjFeed');
    list.innerHTML = '';
    events.slice(-60).forEach(function (e) {
      var li = document.createElement('li');
      li.textContent = '[' + fmtTime(e.ts) + '] ' + feedLine(e);
      list.appendChild(li);
    });
    if (list.lastChild) list.lastChild.scrollIntoView({ block: 'nearest' });
  }

  function countTests(verify) {
    var pass = 0, fail = 0;
    Object.keys(verify || {}).forEach(function (tid) {
      (verify[tid] || []).forEach(function (o) {
        if (o.spec === 'tests') { if (o.ok === true) pass++; else if (o.ok === false) fail++; }
      });
    });
    return { pass: pass, fail: fail };
  }

  function renderReport(rec) {
    var box = $('pjReport');
    if (!rec || (rec.status !== 'completed' && rec.status !== 'done_with_errors' &&
                 rec.status !== 'failed' && rec.status !== 'cancelled')) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    var r = rec.result || {};
    var files = r.files || [];
    var verify = r.verify || {};
    var tests = countTests(verify);
    var diag = r.diagnostics || [];
    var fixed = diag.filter(function (d) { return d.ok; }).length;
    var left = diag.length - fixed;
    var build = r.build || {};
    var engine = r.engine_checks || {};
    var statusText = (rec.status === 'completed' && r.ok)
      ? 'успешно завершён'
      : ((rec.status === 'done_with_errors' ||
          (rec.status === 'completed' && files.length))
         ? (files.length ? 'завершён с ограничениями' : 'не завершён')
         : 'не завершён');
    var req = r.requirements || {};
    var lines = [];
    lines.push(['Статус результата', statusText]);
    var failPhase = r.failed_phase || (r.diagnostics && r.diagnostics.failed_phase) || '—';
    var failError = r.error || rec.error;
    var failType = r.error_type || (r.diagnostics && r.diagnostics.error_type);
    if (failPhase !== '—' || failError) {
      lines.push(['Сбой цикла', 'фаза: ' + failPhase + ', ошибка: ' + String(failError || '—') +
        (failType ? ', тип: ' + failType : '')]);
    }
    if (r.diagnostics && (r.diagnostics.traceback_tail || r.diagnostics.traceback_log)) {
      lines.push(['Диагностика (сохранена на сервере)',
        (r.diagnostics.cause ? 'причина: ' + r.diagnostics.cause + '\n' : '') +
        (r.diagnostics.traceback_log ? 'лог: ' + r.diagnostics.traceback_log + '\n' : '') +
        String(r.diagnostics.traceback_tail || '').slice(-400)]);
    }
    var goalText = String(r.goal_original || '');
    if (!goalText) {
      (rec.events || []).forEach(function (e) {
        if (!goalText && e.data && e.data.goal) goalText = String(e.data.goal);
      });
    }
    lines.push(['Что просил пользователь', goalText.slice(0, 1500)]);
    lines.push(['Реализованные функции', (req.functional || []).map(function (f) { return '• ' + f; }).join('\n') || '—']);
    lines.push(['Созданные файлы', files.map(function (f) { return '• ' + f.path + ' (' + String(f.content || '').split('\n').length + ' строк)'; }).join('\n') || '—']);
    lines.push(['Тесты', 'пройдено: ' + tests.pass + ', провалено: ' + tests.fail]);
    lines.push(['Обнаружено и исправлено ошибок', fixed + ' исправлено, ' + left + ' осталось' + (left ? ' — см. журнал' : '')]);
    var launch = (r.verdict && r.verdict.launch) || (r.quality_gate && r.quality_gate.stages && (r.quality_gate.stages.filter(function (g) { return g.stage === 'launch'; })[0] || {}).status) || '—';
    lines.push(['Что реально запущено и проверено',
      (build.artifact ? '• сборка: ' + build.artifact.name + ' (' + build.artifact.bytes + ' байт)\n' : '') +
      (launch !== '—' ? '• запуск приложения: ' + launch + '\n' : '') +
      (engine.ran !== undefined ? '• движок: ' + (engine.ran ? 'проверки выполнены, ok=' + engine.ok : String(engine.refusal || 'не выполнялся')) + '\n' : '') +
      (r.final_tests ? '• финальные тесты: ' + (r.final_tests.ok ? 'пройдены' : 'провалены') + '\n' : '') +
      '• зелёных проверок: ' + Object.keys(verify).reduce(function (n, k) {
        return n + (verify[k] || []).filter(function (o) { return o.ok === true; }).length; }, 0)]);
    var limits = [].concat(r.limitations || [], build.refusals || [], engine.refusal ? [engine.refusal] : [], r.blocked ? [String(r.blocked)] : []);
    lines.push(['Ограничения внешних моделей и среды', limits.map(function (x) { return '• ' + x; }).join('\n') || 'не выявлено']);
    lines.push(['Оставшиеся ограничения',
      limits.map(function (x) { return '• ' + x; }).join('\n') ||
      (statusText === 'успешно завершён' ? 'не выявлено' : '— (задача не выполнена, причина — в строке «Сбой цикла»)')]);
    lines.push(['Путь к проекту', 'Артефакт: ' + (build.artifact ? build.artifact.name : '—') + ' (скачивается из результата задачи)\nСборка: ' + (r.build_kind || 'auto') + '. Запуск: распакуйте артефакт или откройте файлы задачи кнопкой ниже.']);
    box.innerHTML = '<h3>Итоговый отчёт</h3>';
    lines.forEach(function (pair) {
      var div = document.createElement('div');
      div.className = 'report-row';
      var b = document.createElement('b');
      b.textContent = pair[0];
      var pre = document.createElement('pre');
      pre.className = 'report-text';
      pre.textContent = pair[1] || '—';
      div.appendChild(b);
      div.appendChild(pre);
      box.appendChild(div);
    });
  }

  function renderFiles(rec) {
    var box = $('pjFiles');
    box.innerHTML = '';
    var files = ((rec || {}).result || {}).files || [];
    if (!files.length) { box.hidden = true; return; }
    box.hidden = false;
    files.slice(0, 40).forEach(function (f) {
      var det = document.createElement('details');
      var sum = document.createElement('summary');
      sum.textContent = f.path;
      var pre = document.createElement('pre');
      pre.className = 'file-content';
      pre.textContent = String(f.content || '').split('\n').slice(0, 200).join('\n');
      det.appendChild(sum);
      det.appendChild(pre);
      box.appendChild(det);
    });
  }

  function render(rec) {
    if (!rec) return;
    var events = rec.events || [];
    $('pjName').textContent = 'Задача ' + rec.id.slice(0, 8) + ' · ' + rec.kind;
    var chip = $('pjStatus');
    chip.textContent = rec.status;
    chip.className = 'status-chip ' + rec.status;
    renderStages(events, ['completed', 'done_with_errors', 'failed', 'cancelled'].indexOf(rec.status) >= 0);
    renderFeed(events);
    renderReport(rec);
    renderFiles(rec);
    // honest progress: board tasks when the result is known, stages otherwise
    var board = (rec.result || {}).board || {};
    var counts = (rec.result || {}).status_counts || {};
    if (board.tasks && board.tasks.length) {
      var done = board.tasks.filter(function (t) { return t.status === 'done'; }).length;
      $('pjProgress').textContent += ' · задач выполнено: ' + done + ' из ' + board.tasks.length;
    } else if (counts.unverified) {
      $('pjProgress').textContent += ' · задачи ещё не сформированы';
    }
  }

  function refresh() {
    if (!currentJob || !window.Backend) return;
    Backend.jobs.get(currentJob).then(function (rec) {
      render(rec);
    }).catch(function () { /* offline: keep last view */ });
  }

  function trackJob(jobId) {
    currentJob = jobId;
    try { localStorage.setItem(JOB_KEY, jobId); } catch (e) { /* optional */ }
    refresh();
    if (timer) clearInterval(timer);
    timer = setInterval(function () {
      if (document.hidden) return; // save battery; refresh on return
      refresh();
    }, 5000);
  }

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) refresh();
  });

  $('pjRefresh').addEventListener('click', refresh);
  $('pjFilesToggle').addEventListener('click', function () {
    var box = $('pjFiles');
    box.hidden = !box.hidden;
    if (!box.hidden) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });

  /* auto-open + restore */
  window.VisionJournal = {
    track: function (jobId) {
      trackJob(jobId);
      if (typeof view === 'function') view('journal');
    }
  };
  try {
    var saved = localStorage.getItem(JOB_KEY);
    if (saved) trackJob(saved);
  } catch (e) { /* ignore */ }
})();
