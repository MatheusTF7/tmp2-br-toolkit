import json
import random
import shutil
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tmp2_br_toolkit.desktop import InstallationApi
from tmp2_br_toolkit.drafts import (
    CHUNK,
    SOURCE,
    DraftError,
    DraftRequest,
    DraftRun,
    LocalChatProvider,
    draft_messages,
    draft_schema,
    generate_drafts,
    is_local_url,
    list_models,
    load_settings,
    request_budget,
    save_settings,
)
from tmp2_br_toolkit.store import LibraryStore


def question(prompt, options=("Certa", "Errada um", "Errada dois", "Errada três"), correct=0, **extra):
    return {"topic": "Tema", "difficulty": "media", "prompt": prompt, "options": list(options), "correctIndex": correct, **extra}


DISTINCT = [
    "Qual é o maior planeta do Sistema Solar?", "Quantos lados tem um hexágono?", "Que gás as plantas absorvem?",
    "Em que continente fica o Egito?", "Qual instrumento tem seis cordas?", "Quem pintou a Mona Lisa?",
    "Qual é o metal líquido em temperatura ambiente?", "Quantos minutos tem uma hora?",
    "Que animal é conhecido como rei da selva?", "Qual oceano banha o litoral brasileiro?",
]


def answer(*questions):
    return json.dumps({"questions": list(questions)}, ensure_ascii=False)


class FakeProvider:
    label = "modelo-falso"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, messages, schema):
        self.calls.append((messages, schema))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-drafts-"))
        self.addCleanup(shutil.rmtree, self.workspace, ignore_errors=True)
        self.store = LibraryStore(self.workspace / "library.sqlite")
        self.addCleanup(self.store.close)


class LocalUrlTests(unittest.TestCase):
    def test_only_this_machine_is_accepted(self):
        for url in ("http://127.0.0.1:8080", "http://localhost:11434", "http://[::1]:1234", "https://127.0.0.2"):
            self.assertTrue(is_local_url(url), url)
        for url in ("http://192.168.0.10:8080", "https://example.com", "http://127.0.0.1.nip.io", "file:///C:/x", "127.0.0.1:8080", ""):
            self.assertFalse(is_local_url(url), url)

    def test_provider_refuses_remote_servers_and_accepts_v1_suffix(self):
        with self.assertRaises(DraftError):
            LocalChatProvider("https://api.example.com", "modelo")
        with self.assertRaises(DraftError):
            LocalChatProvider("http://127.0.0.1:8080", " ")
        self.assertEqual(LocalChatProvider("http://127.0.0.1:8080/v1/", "m").url, "http://127.0.0.1:8080")


class RequestTests(unittest.TestCase):
    def test_limits(self):
        for bad in (DraftRequest(count=0), DraftRequest(count=501), DraftRequest(options=5), DraftRequest(difficulty="x"),
                    DraftRequest(topic="t" * 81), DraftRequest(parallel=0), DraftRequest(parallel=5),
                    DraftRequest(preset="desconhecido")):
            with self.assertRaises(DraftError):
                bad.checked()
        self.assertIsNone(DraftRequest(topic="  ").checked().topic)
        self.assertEqual(DraftRequest().checked().preset, "geral")
        self.assertIsNone(DraftRequest(topic="Rios", preset="pop").checked().preset)

    def test_schema_fixes_the_number_of_options(self):
        schema = draft_schema(3, 4)
        item = schema["properties"]["questions"]["items"]
        self.assertEqual(schema["properties"]["questions"]["maxItems"], 3)
        self.assertEqual((item["properties"]["options"]["minItems"], item["properties"]["options"]["maxItems"]), (4, 4))
        self.assertEqual(item["properties"]["correctIndex"]["maximum"], 3)
        self.assertNotIn("narrationScript", item["required"])

    def test_messages_carry_topic_difficulty_and_known_prompts(self):
        messages = draft_messages(DraftRequest(topic="Rios", difficulty="dificil"), 2, ["Pergunta antiga?"])
        user = messages[1]["content"]
        self.assertIn('"Rios"', user)
        self.assertIn("difícil", user)
        self.assertIn("- Pergunta antiga?", user)
        self.assertIn("conhecimentos gerais", draft_messages(DraftRequest().checked(), 1, [])[1]["content"])

    def test_presets_cover_pop_and_geek_culture(self):
        pop = draft_messages(DraftRequest(preset="pop").checked(), 5, [])[1]["content"]
        geek = draft_messages(DraftRequest(preset="geek").checked(), 5, [])[1]["content"]
        mixed = draft_messages(DraftRequest(preset="todos").checked(), 5, [])[1]["content"]
        self.assertIn("cinema", pop)
        self.assertIn("videogames", geek)
        self.assertIn("cultura nerd/geek", mixed)
        for text in (pop, geek, mixed):
            self.assertIn("não mudam com o tempo", text)
        self.assertNotIn("não mudam com o tempo", draft_messages(DraftRequest(preset="geral").checked(), 5, [])[1]["content"])

    def test_budget_grows_with_the_count(self):
        self.assertEqual(request_budget(3), 3)
        self.assertEqual(request_budget(100), 30)
        self.assertEqual(request_budget(500), 150)


class GenerateTests(StoreCase):
    def test_usable_questions_become_drafts_never_approved(self):
        provider = FakeProvider(answer(
            question("Qual é o maior planeta do Sistema Solar?", ("Júpiter", "Marte", "Vênus", "Mercúrio")),
            question("Quantos lados tem um hexágono?", ("Seis", "Cinco", "Oito", "Sete")),
        ))
        run = generate_drafts(provider, DraftRequest(count=2, topic="Ciências"), self.store, rng=random.Random(3))
        self.assertEqual((run.state, len(run.created), run.rejected), ("done", 2, []))
        for entry, correct in zip(run.created, ("Júpiter", "Seis"), strict=True):
            item = self.store.get(entry["id"])
            self.assertEqual(item["status"], "draft")
            self.assertFalse(item["factChecked"])
            self.assertEqual(item["source"], SOURCE)
            self.assertEqual(item["topic"], "Ciências")
            self.assertEqual(item["narrationScript"], item["prompt"])
            self.assertEqual(item["options"][item["correctIndex"]], correct)
            self.assertIn("modelo-falso", item["notes"])
            self.assertTrue(item["blockers"])

    def test_answers_are_shuffled_out_of_the_first_position(self):
        items = [question(prompt, (f"Certa {index}", "B", "C", "D")) for index, prompt in enumerate(DISTINCT)]
        provider = FakeProvider(answer(*items[:CHUNK]), answer(*items[CHUNK:]))
        run = generate_drafts(provider, DraftRequest(count=10), self.store, rng=random.Random(7))
        self.assertEqual(len(run.created), 10)
        positions = {self.store.get(entry["id"])["correctIndex"] for entry in run.created}
        self.assertGreater(len(positions), 1)

    def test_unusable_and_repeated_questions_are_rejected_with_a_reason(self):
        self.store.create(question("Qual é a capital do Ceará?", ("Fortaleza", "Sobral", "Crato", "Iguatu"), narrationScript="x"))
        installed = [{"id": "posicao-1", "prompt": "Em que ano o homem pisou na Lua?"}]
        provider = FakeProvider(answer(
            question("Qual é a capital do Ceará?", ("Fortaleza", "Natal", "Recife", "Salvador")),
            question("Em que ano o homem pisou na Lua?", ("1969", "1970", "1965", "1972")),
            question("Qual cor resulta de azul com amarelo?", ("Verde", "verde ", "Roxo", "Laranja")),
            question("Qual animal é o maior mamífero do planeta?", ("Baleia-azul", "Elefante", "Girafa")),
            question("Qual destes é um número primo de dois dígitos?", ("11", "12", "14", "Todas as anteriores")),
        ), answer(
            question("Qual destes instrumentos tem teclas brancas e pretas?", ("Piano" * 20, "Violão", "Flauta", "Bateria")),
            question("Qual é a capital da França?", ("Paris", "Roma", "Madri", "Berlim")),
            question("Qual é a capital da França?", ("Paris", "Lyon", "Nice", "Lille")),
        ), answer(), answer())
        run = generate_drafts(provider, DraftRequest(count=8), self.store, installed=installed, rng=random.Random(1))
        self.assertEqual(run.requests, request_budget(8))
        self.assertEqual([entry["prompt"] for entry in run.created], ["Qual é a capital da França?"])
        reasons = [entry["reason"] for entry in run.rejected]
        self.assertEqual(sum("parecida" in reason for reason in reasons), 3)
        self.assertTrue(any("repetidas" in reason for reason in reasons))
        self.assertTrue(any("3 alternativas" in reason for reason in reasons))
        self.assertTrue(any("anteriores" in reason for reason in reasons))
        self.assertTrue(any("longa demais" in reason for reason in reasons))
        known = provider.calls[-1][0][1]["content"]
        self.assertIn("Qual é a capital do Ceará?", known)

    def test_more_requests_fill_what_is_missing_then_stop(self):
        provider = FakeProvider(
            "isto não é JSON",
            answer(question("Qual é o símbolo químico do ouro?", ("Au", "Ag", "Fe", "Cu"))),
            answer(question("Qual é o símbolo químico do ouro?", ("Au", "Ag", "Fe", "Cu"))),
        )
        run = generate_drafts(provider, DraftRequest(count=3), self.store)
        self.assertEqual((run.state, run.requests, len(run.created)), ("done", request_budget(3), 1))
        self.assertIn("fora do formato", run.rejected[0]["reason"])
        self.assertIn("Escreva 2 pergunta(s)", provider.calls[2][0][1]["content"])
        self.assertEqual(provider.calls[2][1]["properties"]["questions"]["maxItems"], 2)

    def test_extra_questions_beyond_the_request_are_ignored(self):
        items = [question(prompt) for prompt in DISTINCT[:4]]
        run = generate_drafts(FakeProvider(answer(*items)), DraftRequest(count=2), self.store)
        self.assertEqual(len(run.created), 2)
        self.assertEqual(self.store.counts()["draft"], 2)

    def test_parallel_requests_and_each_draft_announced_when_saved(self):
        lock = threading.Lock()
        letters = random.Random(5)
        active, peak = [0], [0]

        def unique():  # random letters: no two prompts look alike
            return "".join(letters.choice("abcdefghijklmnopqrstuvwxyz ") for _ in range(40)) + "?"

        class Slow:
            label = "lento"

            def complete(self, messages, schema):
                with lock:
                    active[0] += 1
                    peak[0] = max(peak[0], active[0])
                    count = schema["properties"]["questions"]["maxItems"]
                    items = [question(unique()) for _ in range(count)]
                time.sleep(0.05)
                with lock:
                    active[0] -= 1
                return answer(*items)

        announced = []
        run = generate_drafts(Slow(), DraftRequest(count=20, parallel=3), self.store, on_created=announced.append)
        self.assertEqual((run.state, len(run.created)), ("done", 20))
        self.assertEqual(peak[0], 3)
        self.assertEqual([item["id"] for item in announced], [entry["id"] for entry in run.created])
        self.assertEqual(self.store.counts()["draft"], 20)

    def test_cancel_discards_the_answer_in_flight(self):
        run = DraftRun(DraftRequest(count=1))

        class CancelWhileAnswering(FakeProvider):
            def complete(self, messages, schema):
                run.cancel = True
                return super().complete(messages, schema)

        generate_drafts(CancelWhileAnswering(answer(question("Qual é o maior oceano do mundo?"))), run.request, self.store, run=run)
        self.assertEqual((run.state, run.created), ("cancelled", []))
        self.assertEqual(self.store.counts()["draft"], 0)

    def test_server_problems_end_the_run_with_the_message(self):
        run = generate_drafts(FakeProvider(DraftError("Servidor fechado.")), DraftRequest(count=1), self.store)
        self.assertEqual((run.state, run.error), ("error", "Servidor fechado."))


class FakeServer:
    """A local OpenAI-compatible server for the provider tests."""

    def __init__(self, content=None, status=200):
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, body):
                data = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.reply(200, {"object": "list", "data": [{"id": "modelo-b"}, {"id": "modelo-a"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append((self.path, body))
                if status != 200:
                    self.reply(status, {"error": "modelo não encontrado"})
                    return
                self.reply(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class ProviderTests(unittest.TestCase):
    def server(self, **options):
        server = FakeServer(**options)
        self.addCleanup(server.close)
        return server

    def test_request_constrains_the_answer_to_the_schema(self):
        server = self.server(content=answer(question("Qual é a capital do Peru?")))
        provider = LocalChatProvider(server.url, "modelo-a")
        schema = draft_schema(1, 4)
        text = provider.complete([{"role": "user", "content": "oi"}], schema)
        self.assertEqual(json.loads(text)["questions"][0]["prompt"], "Qual é a capital do Peru?")
        path, body = server.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual((body["model"], body["stream"]), ("modelo-a", False))
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertEqual(body["response_format"]["json_schema"]["schema"], schema)

    def test_models_are_listed(self):
        self.assertEqual(list_models(self.server().url), ["modelo-a", "modelo-b"])

    def test_errors_become_messages(self):
        with self.assertRaisesRegex(DraftError, "404"):
            LocalChatProvider(self.server(status=404).url, "x").complete([], {})
        closed = FakeServer()
        url = closed.url
        closed.close()
        with self.assertRaisesRegex(DraftError, "Confira se ele está aberto"):
            LocalChatProvider(url, "x", timeout=2).complete([], {})
        with self.assertRaises(DraftError):
            list_models(url, timeout=1)


class SettingsTests(unittest.TestCase):
    def test_round_trip_and_remote_addresses_are_ignored(self):
        folder = Path(tempfile.mkdtemp(prefix="toolkit-drafts-settings-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = folder / "drafts.json"
        self.assertEqual(load_settings(path), {})
        self.assertEqual(save_settings(path, "http://127.0.0.1:8080/v1", "m"), {"url": "http://127.0.0.1:8080", "model": "m"})
        self.assertEqual(load_settings(path), {"url": "http://127.0.0.1:8080", "model": "m"})
        with self.assertRaises(DraftError):
            save_settings(path, "http://10.0.0.2:8080", "m")
        path.write_text(json.dumps({"url": "https://example.com", "model": "m"}), encoding="utf-8")
        self.assertEqual(load_settings(path), {})


class DesktopDraftTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="toolkit-drafts-api-"))
        self.addCleanup(shutil.rmtree, self.workspace, ignore_errors=True)
        self.api = InstallationApi(self.workspace / "app" / "installation.json")
        self.addCleanup(lambda: self.api._library and self.api._library.close())

    def wait(self):
        for _ in range(200):
            job = self.api.drafts_job()
            if job["state"] != "running":
                return job
            time.sleep(0.02)
        self.fail("a geração não terminou")

    def test_generation_needs_a_configured_server(self):
        self.assertIn("Configure", self.api.drafts_generate({"count": 1})["error"])
        self.assertIn("error", self.api.save_draft_settings("https://example.com", "m"))
        self.assertEqual(self.api.drafts_job(), {"state": "idle"})

    def test_background_generation_fills_the_library(self):
        server = FakeServer(content=answer(question("Qual é o rio mais longo do Brasil?", ("Amazonas", "Paraná", "Tietê", "Xingu"))))
        self.addCleanup(server.close)
        self.assertEqual(self.api.drafts_probe(server.url)["models"], ["modelo-a", "modelo-b"])
        self.assertEqual(self.api.save_draft_settings(server.url, "modelo-a")["settings"]["model"], "modelo-a")
        settings = self.api.get_draft_settings()
        self.assertTrue(settings["reachable"])
        started = self.api.drafts_generate({"count": 1, "topic": "Geografia", "options": 4})
        self.assertIsNone(started["error"])
        job = self.wait()
        self.assertEqual((job["state"], len(job["created"])), ("done", 1))
        listing = self.api.library_list(status="draft")
        self.assertEqual([item["prompt"] for item in listing["questions"]], ["Qual é o rio mais longo do Brasil?"])
        self.assertEqual(server.requests[0][1]["model"], "modelo-a")

    def test_invalid_requests_come_back_as_errors(self):
        self.api.save_draft_settings("http://127.0.0.1:9", "m")
        self.assertIn("1 a 500", self.api.drafts_generate({"count": 600})["error"])
        self.assertIn("pedidos simultâneos", self.api.drafts_generate({"count": 5, "parallel": 9})["error"])


if __name__ == "__main__":
    unittest.main()
