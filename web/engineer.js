/* VISION AI — Инженер (Autonomous Engineer Level 3 dashboard).
   Renders the unified cycle: plan/tasks, agent journal, files, tests, errors,
   fixes, build state and the final result. Talks to the backend job API only. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var currentJob = null;
  var timer = null;

  function status(text) { $('engStatus').textContent = text || ''; }

  function li(text, cls) {
    var el = document.createElement('li');
    el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }

  function renderTasks(board) {
    var list = $('engTasks');
    list.innerHTML = '';
    var tasks = (board && board.tasks) || [];
    if (!tasks.length) { list.appendChild(li('Пока нет задач — запустите цикл.')); return; }
    tasks.forEach(function (t) {
      var mark = t.status === 'done' ? '✓ ' : t.status === 'failed' ? '✗ ' : '· ';
      list.appendChild(li(mark + t.id + ' — ' + t.title + ' (' + (t.files || []).join(', ') + ')'));
    });
  }

  function renderJournal(journal) {
    var list = $('engJournal');
    list.innerHTML = '';
    (journal || []).forEach(function (e) {
      var mark = e.ok === false ? '✗ ' : '· ';
      list.appendChild(li('#' + e.step + ' [' + e.phase + '] ' + e.detail + (e.model ? ' — ' + e.model : '')));
    });
  }

  function renderFiles(files) {
    var list = $('engFiles');
    list.innerHTML = '';
    (files || []).forEach(function (f) {
      list.appendChild(li(f.path + ' — ' + (f.content ? f.content.split('\n').length : 0) + ' строк'));
    });
  }

  function renderTests(result) {
    var list = $('engTests');
    list.innerHTML = '';
    var verify = (result && result.verify) || {};
    Object.keys(verify).forEach(function (tid) {
      (verify[tid] || []).forEach(function (o) {
        var mark = o.ok === true ? '✓ ' : o.ok === false ? '✗ ' : '· ';
        list.appendChild(li(mark + tid + ' ' + o.spec + (o.ok === false ? ' — ' + String(o.detail || '').slice(0, 140) : '')));
      });
    });
    (result.diagnostics || []).forEach(function (d) {
      list.appendChild(li((d.ok ? '✓ исправлено: ' : '✗ не исправлено: ') + d.task +
        ' (попыток ' + d.attempts + (d.regressions && d.regressions.length ? ', регрессии: ' + d.regressions.join(', ') : '') + ')'));
    });
    if (result.quality) {
      list.appendChild(li('Проверки качества: находок ' + String(result.quality.findings) + ''));
    }
  }

  function renderBuild(result) {
    var box = $('engBuildStatus');
    box.innerHTML = '';
    var build = result.build;
    if (build && build.artifact) {
      box.appendChild(li('Сборка: ' + build.artifact.name + ' (' + build.artifact.bytes + ' байт)', 'ok'));
    }
    (build && build.refusals || []).forEach(function (r) {
      box.appendChild(li('Ограничение: ' + r));
    });
    if (result.engine_checks) {
      box.appendChild(li(result.engine_checks.ran
        ? ('Движок: проверки выполнены, ok=' + result.engine_checks.ok)
        : ('Движок: ' + (result.engine_checks.refusal || 'проверки не выполнялись'))));
    }
    box.appendChild(li(result.ok ? 'ИТОГ: цикл завершён успешно' : 'ИТОГ: есть незавершённые шаги — см. журнал'));
    $('engDecisions').textContent = (result.decision_log || []).map(function (d) {
      return '- ' + d.decision + ' | ' + d.rationale;
    }).join('\n') || 'Решения не записаны.';
  }

  function render(result) {
    renderTasks(result.board);
    renderJournal(result.journal);
    renderFiles(result.files);
    renderTests(result);
    renderBuild(result);
  }

  function poll() {
    if (!currentJob || !window.Backend) return;
    Backend.jobs.get(currentJob).then(function (rec) {
      if (rec.state === 'done') {
        status('Цикл завершён.');
        render(rec.result || {});
        stop();
      } else if (rec.state === 'failed' || rec.state === 'error' || rec.state === 'cancelled') {
        status('Задача не выполнена: ' + String(rec.error || rec.state).slice(0, 160));
        stop();
      } else {
        status('Выполняется… состояние: ' + rec.state);
      }
    }).catch(function (error) {
      status('Ошибка связи: ' + error.message);
    });
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  $('engStart').addEventListener('click', function () {
    var goal = $('engGoal').value.trim();
    if (goal.length < 3) { status('Опишите цель проекта.'); return; }
    if (!$('engConsentModel').checked) { status('Нужно согласие на отправку цели внешней модели.'); return; }
    var opts = { build_kind: $('engBuild').value };
    var pid = $('engProject').value.trim();
    if (pid) opts.project_id = pid.replace(/[^a-zA-Z0-9._-]/g, '').slice(0, 64);
    var web = $('engWebcheck').value.trim();
    if (web) opts.webcheck_url = web;
    status('Отправка задачи…');
    Backend.submitAutonomous(goal, $('engConsentExec').checked, opts).then(function (job) {
      currentJob = job.id;
      status('Задача ' + job.id.slice(0, 8) + ' принята.');
      stop();
      timer = setInterval(poll, 5000);
      poll();
    }).catch(function (error) {
      status('Ошибка: ' + error.message);
    });
  });

  $('engRefresh').addEventListener('click', function () {
    if (currentJob) { poll(); } else { status('Нет активной задачи.'); }
  });
})();
