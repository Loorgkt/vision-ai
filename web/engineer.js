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
      var info = e.detail || [e.task, e.error, e.files && e.files.join(', ')].filter(Boolean).join(' ');
      list.appendChild(li('#' + (e.step || '·') + ' [' + (e.phase || '?') + '] ' + (info || '') + (e.model ? ' — ' + e.model : '')));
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
      var st = rec.state || rec.status;
      if (st === 'done_with_errors') {
        status('Задача завершена с ошибками — проект не создан успешно. Откройте «Журнал проекта».');
        render(rec.result || {});
        stop();
      } else if (st === 'done' || st === 'completed') {
        status('Цикл завершён.' + ((rec.result && rec.result.ok === false)
          ? ' Есть ограничения — откройте «Журнал проекта».' : ''));
        render(rec.result || {});
        stop();
      } else if (st === 'failed' || st === 'error' || st === 'cancelled') {
        status('Задача не выполнена: ' + String(rec.error || st).slice(0, 160));
        render(rec.result || {});
        stop();
      } else if (st === 'paused') {
        status('Пауза после перегрузки модели — продолжение автоматически (попытка ' + (rec.attempts || 1) + ' из 3).');
      } else if (st === 'queued') {
        status('Задача в очереди — скоро начнётся.');
      } else {
        status('Выполняется… состояние: ' + st);
      }
    }).catch(function (error) {
      if (error && error.status === 404) {
        stop();
        currentJob = null;
        try { localStorage.removeItem(ENG_JOB_KEY); } catch (e) { /* ignore */ }
        status('Сохранённая задача не найдена на сервере — запустите цикл заново.');
        return;
      }
      status('Ошибка связи: ' + error.message);
    });
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  /* ---- long-goal input: live counter + safe local draft ----
     The text is never sliced anywhere: over-limit input is reported
     explicitly (maxlength plus a hard check before submit). */
  var DRAFT_KEY = 'vision-eng-goal-draft';
  var draftTimer = null;

  function updateCounter() {
    var len = $('engGoal').value.length;
    var el = $('engGoalCount');
    el.textContent = len.toLocaleString('ru-RU') + ' / 20 000';
    el.className = 'char-count' + (len > 19000 ? ' over' : len > 16000 ? ' warn' : '');
  }

  function saveDraft() {
    try { localStorage.setItem(DRAFT_KEY, JSON.stringify({ text: $('engGoal').value, ts: Date.now() })); }
    catch (e) { /* storage unavailable — the draft is optional */ }
  }

  function restoreDraft() {
    try {
      var raw = localStorage.getItem(DRAFT_KEY);
      if (!raw) return;
      var saved = JSON.parse(raw);
      if (saved && typeof saved.text === 'string' && saved.text && !$('engGoal').value) {
        $('engGoal').value = saved.text.slice(0, 20000);
        status('Восстановлен черновик с этого устройства.');
      }
    } catch (e) { /* corrupted draft is ignored */ }
    updateCounter();
  }

  function clearDraft() {
    try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
  }

  $('engGoal').addEventListener('input', function () {
    updateCounter();
    if (draftTimer) clearTimeout(draftTimer);
    draftTimer = setTimeout(saveDraft, 600);
  });
  restoreDraft();
  updateCounter();

  /* ---- safe submit: no infinite «Отправка задачи…», no duplicate jobs ---- */
  var submitting = false;
  var ENG_JOB_KEY = 'vision-eng-job';

  function saveEngJob(id) {
    try { localStorage.setItem(ENG_JOB_KEY, id); } catch (e) { /* optional */ }
  }

  /* Stable per goal+options within a 5-minute window: a repeat press of the
     same submission is deduplicated by the server (Idempotency-Key). */
  function idempotencyKey(goal, opts) {
    var s = goal + '|' + JSON.stringify(opts || {});
    var h = 0x811c9dc5;
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = (h + ((h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24))) >>> 0;
    }
    return 'eng-' + Math.floor(Date.now() / 300000).toString(36) + '-' + h.toString(16) + '-' + s.length.toString(36);
  }

  $('engStart').addEventListener('click', function () {
    if (submitting) { status('Задача уже отправляется — дождитесь ответа сервера.'); return; }
    var goal = $('engGoal').value.trim();
    if (goal.length < 3) { status('Опишите цель проекта.'); return; }
    if (goal.length > 20000) {
      status('Текст длиннее 20 000 символов (' + goal.length + ') — сократите или разбейте задание. Текст не обрезается автоматически.');
      return;
    }
    if (!$('engConsentModel').checked) { status('Нужно согласие на отправку цели внешней модели.'); return; }
    var opts = { build_kind: $('engBuild').value };
    var pid = $('engProject').value.trim();
    if (pid) opts.project_id = pid.replace(/[^a-zA-Z0-9._-]/g, '').toLowerCase().slice(0, 64);
    var web = $('engWebcheck').value.trim();
    if (web) opts.webcheck_url = web;
    submitting = true;
    $('engStart').disabled = true;
    status('Отправка задачи…');
    var done = function () {
      submitting = false;
      try { $('engStart').disabled = false; } catch (e) { /* ignore */ }
    };
    var request;
    try {
      request = Backend.submitAutonomous(goal, $('engConsentExec').checked, opts, idempotencyKey(goal, opts));
    } catch (error) {
      done();
      status('Ошибка: ' + error.message);
      return;
    }
    request.then(function (job) {
      if (!job || typeof job.id !== 'string' || !/^[0-9a-f]{32}$/.test(job.id)) {
        throw new Error('Backend не подтвердил создание задачи — запуск не отмечается.');
      }
      currentJob = job.id;
      saveEngJob(job.id);
      clearDraft();
      if (window.VisionJournal) window.VisionJournal.track(job.id);
      status('Задача ' + job.id.slice(0, 8) + ' принята' +
        (job.created === false ? ' (повторное нажатие — новая задача не создавалась)' : '') + '.');
      stop();
      timer = setInterval(poll, 5000);
      poll();
    }).catch(function (error) {
      status('Ошибка: ' + error.message);
    }).then(done, done);
  });

  $('engRefresh').addEventListener('click', function () {
    if (currentJob) { poll(); } else { status('Нет активной задачи.'); }
  });

  /* ---------------- Background Job Engine panel ----------------
     Restores the task list on every load, polls while the page is open and
     lets the user cancel tasks. Execution itself always happens server-side. */
  var known = {};

  function chip(status) {
    var marks = { queued: '·', running: '▶', paused: '⏸', completed: '✓',
                  done_with_errors: '⚠', failed: '✗', cancelled: '⊘' };
    return (marks[status] || '·') + ' ' + status;
  }

  function renderJobs(jobs) {
    var list = $('engJobs');
    if (!list) return;
    list.innerHTML = '';
    if (!jobs.length) { list.appendChild(li('Задач пока нет.')); return; }
    jobs.slice(0, 12).forEach(function (j) {
      var line = li(chip(j.status || j.state) + ' — ' + j.kind + ' · ' + j.id.slice(0, 8));
      if (j.status === 'running' || j.status === 'queued' || j.status === 'paused') {
        var btn = document.createElement('button');
        btn.className = 'secondary';
        btn.textContent = 'отменить';
        btn.style.marginLeft = '8px';
        btn.addEventListener('click', function () {
          btn.disabled = true;
          Backend.jobs.cancel(j.id).then(refreshJobs).catch(function (e) { status('Отмена: ' + e.message); });
        });
        line.appendChild(btn);
      }
      list.appendChild(line);
    });
  }

  function refreshJobs() {
    if (!window.Backend || !Backend.jobs) return;
    Backend.jobs.list().then(function (out) {
      var jobs = out.jobs || [];
      renderJobs(jobs);
      jobs.forEach(function (j) {
        var prev = known[j.id];
        known[j.id] = j.status || j.state;
        if (prev && prev !== (j.status || j.state) &&
            (j.status === 'completed' || j.status === 'done_with_errors' || j.status === 'failed')) {
          foregroundNotify('Задача ' + j.status, j.kind + ' · ' + j.id.slice(0, 8));
        }
      });
    }).catch(function () { /* offline: keep last view */ });
  }

  function foregroundNotify(title, body) {
    try {
      if ('Notification' in window && Notification.permission === 'granted') {
        new Notification(title, { body: body, icon: './icons/icon-192.png' });
      }
    } catch (e) { /* notifications are optional */ }
  }

  $('engCancelAll').addEventListener('click', function () {
    Backend.jobs.list().then(function (out) {
      var active = (out.jobs || []).filter(function (j) {
        return j.status === 'running' || j.status === 'queued' || j.status === 'paused';
      });
      return Promise.all(active.map(function (j) { return Backend.jobs.cancel(j.id); }));
    }).then(refreshJobs).catch(function (e) { status('Ошибка: ' + e.message); });
  });

  $('engNotesBtn').addEventListener('click', function () {
    Backend.notifications().then(function (out) {
      var items = out.notifications || [];
      $('engPushStatus').textContent = items.length
        ? items.slice(0, 3).map(function (n) { return n.title + ' — ' + n.body; }).join(' | ')
        : 'Уведомлений пока нет.';
      return Backend.notificationsRead(items.map(function (n) { return n.id; }));
    }).catch(function (e) { $('engPushStatus').textContent = 'Ошибка: ' + e.message; });
  });

  function urlB64ToUint8Array(base64) {
    var pad = '='.repeat((4 - base64.length % 4) % 4);
    var raw = atob((base64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }

  $('engPushBtn').addEventListener('click', function () {
    var out = $('engPushStatus');
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
      out.textContent = 'Ваш браузер не поддерживает web-push. На iPhone уведомления работают только в PWA, добавленной на «Домой» (iOS 16.4+). Задачи выполняются и без уведомлений.';
      return;
    }
    out.textContent = 'Запрашиваю разрешение…';
    Notification.requestPermission().then(function (perm) {
      if (perm !== 'granted') { out.textContent = 'Разрешение не выдано — уведомления отключены, задачи работают как обычно.'; return; }
      return navigator.serviceWorker.ready.then(function (reg) {
        return Backend.vapidKey().then(function (k) {
          if (!k.key) { out.textContent = 'Сервер не настроил push — уведомления будут показываться только при открытой странице.'; return; }
          return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(k.key) });
        }).then(function (sub) {
          if (!sub) return;
          return Backend.pushSubscribe(sub.toJSON()).then(function () {
            out.textContent = 'Уведомления о завершении задач включены.';
          });
        });
      });
    }).catch(function (e) { out.textContent = 'Не удалось включить: ' + e.message; });
  });

  /* Restore the last submitted job after reload/reopen. */
  try {
    var savedJob = localStorage.getItem(ENG_JOB_KEY);
    if (savedJob && /^[0-9a-f]{32}$/.test(savedJob)) {
      currentJob = savedJob;
      status('Восстановлена задача ' + savedJob.slice(0, 8) + ' — обновляю состояние.');
      timer = setInterval(poll, 5000);
      poll();
    }
  } catch (e) { /* storage optional */ }

  refreshJobs();
  setInterval(refreshJobs, 6000);
})();
