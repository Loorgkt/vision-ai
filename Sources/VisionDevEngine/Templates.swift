// Templates.swift — рабочие шаблоны проектов Этапа 3.
// Каждый шаблон — реальный, самодостаточный код, который проходит
// CodeValidator (это проверяется тестами).

import Foundation

public struct TemplateFile: Equatable, Sendable {
    public var path: String
    public var content: String

    public init(path: String, content: String) {
        self.path = path
        self.content = content
    }
}

public enum Templates {
    /// Файлы-заготовки для типа проекта (с подстановкой имени).
    public static func files(for kind: ProjectKind, projectName: String) -> [TemplateFile] {
        let safeName = projectName.isEmpty ? "Проект" : projectName
        switch kind {
        case .website: return website(name: safeName)
        case .webApp: return webApp(name: safeName)
        case .game: return game(name: safeName)
        case .python: return python(name: safeName)
        case .pythonGUI: return pythonGUI(name: safeName)
        case .telegramBot: return telegramBot(name: safeName)
        }
    }

    // MARK: - Сайт

    private static func website(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "index.html", content: """
            <!DOCTYPE html>
            <html lang="ru">
            <head>
              <meta charset="utf-8">
              <meta name="viewport" content="width=device-width, initial-scale=1">
              <title>\(name)</title>
              <link rel="stylesheet" href="styles.css">
            </head>
            <body>
              <header class="hero">
                <h1>\(name)</h1>
                <p>Сайт, созданный AI Developer Engine.</p>
                <a class="button" href="#about">Узнать больше</a>
              </header>
              <section id="about" class="about">
                <h2>О проекте</h2>
                <p>Отредактируйте файлы в редакторе движка — структура уже готова.</p>
              </section>
              <footer>
                <p>© 2026 \(name)</p>
              </footer>
              <script src="script.js"></script>
            </body>
            </html>
            """),
            TemplateFile(path: "styles.css", content: """
            :root {
              --accent: #4f8cff;
              --bg: #0f1220;
              --text: #e8ecf8;
            }

            * {
              box-sizing: border-box;
            }

            body {
              margin: 0;
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
              background: var(--bg);
              color: var(--text);
              line-height: 1.6;
            }

            .hero {
              min-height: 60vh;
              display: flex;
              flex-direction: column;
              align-items: center;
              justify-content: center;
              text-align: center;
              padding: 2rem;
            }

            .hero h1 {
              font-size: 3rem;
              margin: 0 0 0.5rem;
            }

            .button {
              display: inline-block;
              margin-top: 1.5rem;
              padding: 0.75rem 1.5rem;
              background: var(--accent);
              color: #fff;
              border-radius: 8px;
              text-decoration: none;
            }

            .about {
              max-width: 720px;
              margin: 0 auto;
              padding: 2rem;
            }

            footer {
              text-align: center;
              padding: 2rem;
              opacity: 0.6;
            }
            """),
            TemplateFile(path: "script.js", content: """
            document.addEventListener("DOMContentLoaded", function () {
              var link = document.querySelector(".button");
              if (link) {
                link.addEventListener("click", function (event) {
                  event.preventDefault();
                  var target = document.querySelector("#about");
                  if (target) {
                    target.scrollIntoView({ behavior: "smooth" });
                  }
                });
              }
              console.log("Сайт «\(name)» загружен.");
            });
            """),
        ]
    }

    // MARK: - Веб-приложение (список задач)

    private static func webApp(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "index.html", content: """
            <!DOCTYPE html>
            <html lang="ru">
            <head>
              <meta charset="utf-8">
              <meta name="viewport" content="width=device-width, initial-scale=1">
              <title>\(name)</title>
              <link rel="stylesheet" href="styles.css">
            </head>
            <body>
              <main class="app">
                <h1>\(name)</h1>
                <form id="add-form">
                  <input id="add-input" type="text" placeholder="Новая задача" autocomplete="off">
                  <button type="submit">Добавить</button>
                </form>
                <ul id="task-list"></ul>
                <p id="empty-note">Задач пока нет.</p>
              </main>
              <script src="app.js"></script>
            </body>
            </html>
            """),
            TemplateFile(path: "styles.css", content: """
            body {
              margin: 0;
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
              background: #101418;
              color: #eef2f7;
              display: flex;
              justify-content: center;
              padding-top: 10vh;
            }

            .app {
              width: min(480px, 92vw);
            }

            #add-form {
              display: flex;
              gap: 0.5rem;
              margin-bottom: 1rem;
            }

            #add-input {
              flex: 1;
              padding: 0.7rem 0.9rem;
              border-radius: 8px;
              border: 1px solid #2a3440;
              background: #161c24;
              color: inherit;
              font-size: 1rem;
            }

            button {
              padding: 0.7rem 1rem;
              border: none;
              border-radius: 8px;
              background: #3b82f6;
              color: #fff;
              font-size: 1rem;
              cursor: pointer;
            }

            #task-list {
              list-style: none;
              padding: 0;
              margin: 0;
            }

            #task-list li {
              display: flex;
              align-items: center;
              gap: 0.6rem;
              padding: 0.7rem 0.9rem;
              border: 1px solid #2a3440;
              border-radius: 8px;
              margin-bottom: 0.5rem;
              background: #161c24;
            }

            #task-list li.done span {
              text-decoration: line-through;
              opacity: 0.5;
            }

            #empty-note {
              opacity: 0.5;
            }
            """),
            TemplateFile(path: "app.js", content: """
            (function () {
              var STORAGE_KEY = "\(name)-tasks";
              var form = document.getElementById("add-form");
              var input = document.getElementById("add-input");
              var list = document.getElementById("task-list");
              var emptyNote = document.getElementById("empty-note");

              function load() {
                try {
                  var raw = window.localStorage.getItem(STORAGE_KEY);
                  return raw ? JSON.parse(raw) : [];
                } catch (error) {
                  return [];
                }
              }

              function save(tasks) {
                window.localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks));
              }

              var tasks = load();

              function render() {
                list.innerHTML = "";
                emptyNote.hidden = tasks.length > 0;
                tasks.forEach(function (task, index) {
                  var item = document.createElement("li");
                  if (task.done) {
                    item.className = "done";
                  }
                  var checkbox = document.createElement("input");
                  checkbox.type = "checkbox";
                  checkbox.checked = task.done;
                  checkbox.addEventListener("change", function () {
                    tasks[index].done = checkbox.checked;
                    save(tasks);
                    render();
                  });
                  var text = document.createElement("span");
                  text.textContent = task.text;
                  var remove = document.createElement("button");
                  remove.textContent = "×";
                  remove.addEventListener("click", function () {
                    tasks.splice(index, 1);
                    save(tasks);
                    render();
                  });
                  item.appendChild(checkbox);
                  item.appendChild(text);
                  item.appendChild(remove);
                  list.appendChild(item);
                });
              }

              form.addEventListener("submit", function (event) {
                event.preventDefault();
                var text = input.value.trim();
                if (!text) {
                  return;
                }
                tasks.push({ text: text, done: false });
                save(tasks);
                input.value = "";
                render();
              });

              render();
            })();
            """),
        ]
    }

    // MARK: - Игра (Змейка на canvas)

    private static func game(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "index.html", content: """
            <!DOCTYPE html>
            <html lang="ru">
            <head>
              <meta charset="utf-8">
              <meta name="viewport" content="width=device-width, initial-scale=1">
              <title>\(name)</title>
              <link rel="stylesheet" href="styles.css">
            </head>
            <body>
              <main class="game">
                <h1>\(name)</h1>
                <p class="score">Очки: <span id="score">0</span></p>
                <canvas id="board" width="320" height="320"></canvas>
                <p class="hint">Стрелки или WASD — управление. Пробел — рестарт.</p>
                <p id="game-over" class="game-over" hidden>Игра окончена</p>
              </main>
              <script src="game.js"></script>
            </body>
            </html>
            """),
            TemplateFile(path: "styles.css", content: """
            body {
              margin: 0;
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
              background: #0b0f14;
              color: #e7eef7;
              display: flex;
              justify-content: center;
              padding-top: 6vh;
            }

            .game {
              text-align: center;
            }

            canvas {
              background: #121a24;
              border: 2px solid #2b3947;
              border-radius: 8px;
              touch-action: none;
            }

            .score {
              font-size: 1.2rem;
            }

            .hint {
              opacity: 0.6;
              font-size: 0.9rem;
            }

            .game-over {
              color: #ff6b6b;
              font-weight: 600;
            }
            """),
            TemplateFile(path: "game.js", content: """
            (function () {
              var canvas = document.getElementById("board");
              var ctx = canvas.getContext("2d");
              var scoreElement = document.getElementById("score");
              var gameOverElement = document.getElementById("game-over");
              var cell = 16;
              var size = canvas.width / cell;
              var snake;
              var direction;
              var nextDirection;
              var food;
              var score;
              var timer;

              function reset() {
                snake = [
                  { x: 8, y: 8 },
                  { x: 7, y: 8 },
                  { x: 6, y: 8 }
                ];
                direction = { x: 1, y: 0 };
                nextDirection = direction;
                score = 0;
                placeFood();
                scoreElement.textContent = "0";
                gameOverElement.hidden = true;
                if (timer) {
                  window.clearInterval(timer);
                }
                timer = window.setInterval(tick, 140);
              }

              function placeFood() {
                food = {
                  x: Math.floor(Math.random() * size),
                  y: Math.floor(Math.random() * size)
                };
                for (var i = 0; i < snake.length; i += 1) {
                  if (snake[i].x === food.x && snake[i].y === food.y) {
                    placeFood();
                    return;
                  }
                }
              }

              function tick() {
                direction = nextDirection;
                var head = {
                  x: snake[0].x + direction.x,
                  y: snake[0].y + direction.y
                };
                if (
                  head.x < 0 ||
                  head.y < 0 ||
                  head.x >= size ||
                  head.y >= size ||
                  snake.some(function (part) {
                    return part.x === head.x && part.y === head.y;
                  })
                ) {
                  window.clearInterval(timer);
                  gameOverElement.hidden = false;
                  return;
                }
                snake.unshift(head);
                if (head.x === food.x && head.y === food.y) {
                  score += 1;
                  scoreElement.textContent = String(score);
                  placeFood();
                } else {
                  snake.pop();
                }
                draw();
              }

              function draw() {
                ctx.fillStyle = "#121a24";
                ctx.fillRect(0, 0, canvas.width, canvas.height);
                ctx.fillStyle = "#4ade80";
                snake.forEach(function (part) {
                  ctx.fillRect(part.x * cell + 1, part.y * cell + 1, cell - 2, cell - 2);
                });
                ctx.fillStyle = "#ff6b6b";
                ctx.fillRect(food.x * cell + 1, food.y * cell + 1, cell - 2, cell - 2);
              }

              function turn(x, y) {
                if (x === -direction.x && y === -direction.y) {
                  return;
                }
                nextDirection = { x: x, y: y };
              }

              document.addEventListener("keydown", function (event) {
                var key = event.key.toLowerCase();
                if (key === "arrowup" || key === "w") {
                  turn(0, -1);
                } else if (key === "arrowdown" || key === "s") {
                  turn(0, 1);
                } else if (key === "arrowleft" || key === "a") {
                  turn(-1, 0);
                } else if (key === "arrowright" || key === "d") {
                  turn(1, 0);
                } else if (key === " ") {
                  reset();
                }
              });

              reset();
              draw();
            })();
            """),
        ]
    }

    // MARK: - Python (консольная программа)

    private static func python(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "main.py", content: """
            #!/usr/bin/env python3
            \"\"\"\(name) — консольная программа, созданная AI Developer Engine.

            Запуск: python3 main.py [имя]
            \"\"\"

            import sys


            def greet(name: str) -> str:
                return f"Привет, {name}!"


            def main(argv: list[str]) -> int:
                name = argv[1] if len(argv) > 1 else "мир"
                print(greet(name))
                print("Программа запущена успешно.")
                return 0


            if __name__ == "__main__":
                sys.exit(main(sys.argv))
            """),
            TemplateFile(path: "README.md", content: """
            # \(name)

            Консольная Python-программа.

            ## Запуск

            ```bash
            python3 main.py
            python3 main.py Имя
            ```

            ## Проверка

            Движок выполняет статическую проверку синтаксиса (отступы,
            скобки, строки). Итоговый запуск — в среде с Python 3.
            """),
        ]
    }

    // MARK: - GUI-приложение (Python + tkinter)

    private static func pythonGUI(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "main.py", content: """
            #!/usr/bin/env python3
            \"\"\"
            \(name) — GUI-приложение (tkinter).

            Запуск (настольная среда с дисплеем): python3 main.py
            На iPhone не запускается: проверяется статически, экспорт для
            настольного запуска.
            \"\"\"

            import tkinter as tk
            from tkinter import ttk


            class App:
                def __init__(self, root: tk.Tk) -> None:
                    root.title("\(name)")
                    root.geometry("360x240")
                    self.label = ttk.Label(root, text="Добро пожаловать!")
                    self.label.pack(pady=16)
                    button = ttk.Button(root, text="Нажми меня", command=self.on_click)
                    button.pack(pady=8)
                    self.count = 0

                def on_click(self) -> None:
                    self.count += 1
                    self.label.config(text="Нажатий: {0}".format(self.count))


            def main() -> int:
                root = tk.Tk()
                App(root)
                root.mainloop()
                return 0


            if __name__ == "__main__":
                raise SystemExit(main())
            """),
            TemplateFile(path: "README.md", content: """
            # \(name) — GUI (tkinter)

            ## Запуск (настольная среда)

            ```bash
            python3 main.py
            ```

            ## Проверка движком

            Статическая проверка синтаксиса (py_compile). Полный запуск
            требует дисплея — на iPhone невозможен (честное ограничение).
            """),
        ]
    }

    // MARK: - Telegram-бот (long polling, без внешних зависимостей)

    private static func telegramBot(name: String) -> [TemplateFile] {
        [
            TemplateFile(path: "bot.py", content: """
            #!/usr/bin/env python3
            \"\"\"
            \(name) — Telegram-бот (long polling, только стандартная библиотека).

            Настройка: задайте переменную окружения BOT_TOKEN.
            Запуск:    python3 bot.py
            \"\"\"

            import json
            import os
            import sys
            import urllib.error
            import urllib.parse
            import urllib.request

            API_BASE = "https://api.telegram.org"


            def api_url(method: str) -> str:
                token = os.environ.get("BOT_TOKEN", "")
                if not token:
                    raise SystemExit("Не задан BOT_TOKEN")
                return "{0}/bot{1}/{2}".format(API_BASE, token, method)


            def call_api(method: str, params: dict | None = None) -> dict:
                data = None
                headers = {}
                if params is not None:
                    data = urllib.parse.urlencode(params).encode("utf-8")
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
                request = urllib.request.Request(api_url(method), data=data, headers=headers)
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if not payload.get("ok"):
                    raise RuntimeError("Telegram API error: {0}".format(payload))
                return payload["result"]


            def handle_message(message: dict) -> None:
                chat_id = message["chat"]["id"]
                text = message.get("text", "")
                reply = "Вы написали: {0}".format(text) if text else "Пустое сообщение."
                call_api("sendMessage", {"chat_id": chat_id, "text": reply})


            def main() -> int:
                offset = 0
                print("Бот запущен.")
                while True:
                    updates = call_api("getUpdates", {"offset": offset, "timeout": 20})
                    for update in updates:
                        offset = update["update_id"] + 1
                        message = update.get("message")
                        if message:
                            handle_message(message)
                return 0


            if __name__ == "__main__":
                try:
                    sys.exit(main())
                except urllib.error.URLError as error:
                    print("Сетевая ошибка: {0}".format(error), file=sys.stderr)
                    sys.exit(1)
            """),
            TemplateFile(path: "README.md", content: """
            # \(name) — Telegram-бот

            Long polling, только стандартная библиотека Python (без pip-зависимостей).

            ## Запуск (в среде с Python 3 и сетью)

            ```bash
            export BOT_TOKEN="токен от @BotFather"
            python3 bot.py
            ```

            ## Проверка

            Движок выполняет статическую проверку синтаксиса. Запуск бота
            требует сети и токена — выполняется в среде выполнения, а не
            на iPhone.
            """),
        ]
    }
}
