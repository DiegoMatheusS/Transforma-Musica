"""Piano Studio: site local para baixar audio e gerar MIDI."""
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

AQUI = Path(__file__).resolve().parent
CONFIG = Path.home() / ".piano_studio.json"
PADRAO = Path.home() / "Downloads" / "PianoStudio"
DEMUCS = Path(os.environ.get("PIANO_DEMUCS", Path.home() / "demucs_env" / "Scripts" / "python.exe"))
CRIACAO = Path(os.environ.get("PIANO_CRIACAO", "E:/CRIAÇÃO"))
PASTAS_SEPARACAO = {"voz": ("pasta_voz", "Só voz"), "fundo": ("pasta_fundo", "Melodia")}
CHAVES = {"midi": "pasta_midi", "voz": "pasta_voz", "fundo": "pasta_fundo"}
PORTA = int(os.environ.get("PIANO_PORTA", "8765"))
TOKEN = secrets.token_hex(16)
AUDIOS = {".wav", ".mp3", ".m4a", ".flac", ".ogg"}
SITES_VIDEO = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
# Uma fila por tipo de tarefa: baixar, separar, MIDI e pastas nao esperam um pelo outro.
FILAS = {nome: threading.Lock() for nome in ("baixar", "separar", "midi", "pasta")}
SEPARADOS = {}  # evita separar de novo a mesma musica com a mesma qualidade


def ler_config():
    try:
        dados = json.loads(CONFIG.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def ler_pasta(chave, padrao):
    try:
        pasta = Path(ler_config()[chave])
        pasta.mkdir(parents=True, exist_ok=True)
        return pasta
    except (OSError, KeyError, TypeError):
        return padrao


def salvar_pasta(caminho, chave):
    global PASTA, PASTA_MIDI
    pasta = Path(caminho.strip().strip('"'))
    if not pasta.is_absolute():
        raise RuntimeError("Informe o caminho completo, por exemplo E:\\CRIACAO")
    pasta.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({**ler_config(), chave: str(pasta)}), encoding="utf-8")
    if chave == "pasta_midi":
        PASTA_MIDI = pasta
    elif chave == "pasta":
        PASTA = pasta


def pasta_separada(tipo):
    """Pasta escolhida; senao E:/CRIACAO (se existir); senao a pasta de saida."""
    chave, nome = PASTAS_SEPARACAO[tipo]
    escolhida = ler_config().get(chave)
    if escolhida:
        return Path(escolhida)
    return CRIACAO / nome if CRIACAO.is_dir() else PASTA


def pasta_midi():
    """Enquanto nao for escolhida, o MIDI vai para a mesma pasta dos audios."""
    return PASTA_MIDI or PASTA


def pastas():
    return {"pasta": str(PASTA), "midi": str(pasta_midi()),
            "voz": str(pasta_separada("voz")), "fundo": str(pasta_separada("fundo"))}


def escolher_pasta():
    # Janela nativa do Windows: nao depende do tkinter, que falta em algumas instalacoes.
    codigo = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f=New-Object System.Windows.Forms.Form; $f.TopMost=$true; "
        "$d=New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$d.Description='Escolha a pasta de saida'; "
        "$d.SelectedPath=[Environment]::GetFolderPath('MyDocuments'); "
        "if($d.ShowDialog($f) -eq 'OK'){$d.SelectedPath}; $f.Dispose()"
    )
    return rodar(["powershell", "-NoProfile", "-STA", "-Command", codigo]).strip()


PASTA = ler_pasta("pasta", PADRAO)
PASTA_MIDI = ler_pasta("pasta_midi", None)


def rodar(comando):
    ambiente = dict(os.environ, PYTHONUTF8="1")
    r = subprocess.run(comando, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=ambiente)
    if r.returncode:
        linhas = [x for x in (r.stderr or r.stdout).splitlines() if x.strip()]
        raise RuntimeError("\n".join(linhas[-4:]) or "Falha sem mensagem.")
    return r.stdout


def baixar(link):
    alvo = urlparse(link)
    if alvo.scheme not in ("http", "https") or alvo.hostname not in SITES_VIDEO:
        raise RuntimeError("Cole um link valido do YouTube.")
    if not shutil.which("yt-dlp") or not shutil.which("ffmpeg"):
        raise RuntimeError("yt-dlp ou ffmpeg nao encontrado. No CMD: winget install yt-dlp.yt-dlp")
    saida = rodar(["yt-dlp", "--no-playlist", "--encoding", "utf-8", "-x", "--audio-format", "wav",
                   "-o", str(PASTA / "%(title)s.%(ext)s"), "--no-simulate",
                   "--print", "after_move:filepath", "--", link])
    return Path(saida.strip().splitlines()[-1]).name


def arquivo_seguro(nome):
    base = pasta_midi() if Path(nome).suffix.lower() == ".mid" else PASTA
    caminho = base / Path(nome).name
    if not caminho.is_file() and Path(nome).suffix.lower() != ".mid":
        for tipo in PASTAS_SEPARACAO:
            if (pasta_separada(tipo) / Path(nome).name).is_file():
                return pasta_separada(tipo) / Path(nome).name
    if not caminho.is_file():
        raise RuntimeError("Arquivo nao encontrado.")
    return caminho


def separar(entrada, qualidade):
    """Gera dois audios: so a voz e sem a voz. Devolve os caminhos."""
    base = re.sub(r" \((so voz|sem voz)\)$", "", entrada.stem)
    voz = pasta_separada("voz") / f"{base} (so voz).wav"
    fundo = pasta_separada("fundo") / f"{base} (sem voz).wav"
    if entrada in (voz, fundo):
        raise RuntimeError("Esse audio ja foi separado. Escolha a musica original ou 'Usar como esta'.")
    if not DEMUCS.is_file():
        raise RuntimeError("Separador nao instalado. Feche tudo e abra o iniciar.bat de novo.")
    modelo = "htdemucs_ft" if qualidade == "melhor" else "htdemucs"
    voz.parent.mkdir(parents=True, exist_ok=True)
    fundo.parent.mkdir(parents=True, exist_ok=True)
    chave = (str(entrada), entrada.stat().st_mtime, str(voz), str(fundo))
    with FILAS["separar"]:
        if SEPARADOS.get(chave) != modelo or not (voz.is_file() and fundo.is_file()):
            SEPARADOS.pop(chave, None)
            with tempfile.TemporaryDirectory(dir=voz.parent) as temp:
                rodar([str(DEMUCS), "-m", "demucs", "-n", modelo, "--two-stems=vocals",
                       "--filename", "{stem}.{ext}", "-o", temp, str(entrada)])
                shutil.move(Path(temp) / modelo / "vocals.wav", voz)
                shutil.move(Path(temp) / modelo / "no_vocals.wav", fundo)
            SEPARADOS[chave] = modelo
    return voz, fundo


def converter(d):
    entrada = arquivo_seguro(d["arquivo"])
    if d.get("preparo") in ("voz", "fundo"):
        voz, fundo = separar(entrada, d.get("qualidade"))
        entrada = voz if d["preparo"] == "voz" else fundo
    modo = "melodia" if d.get("modo") == "melodia" else "completo"

    def numero(chave, menor, maior):
        return str(min(maior, max(menor, float(d[chave]))))

    with FILAS["midi"]:
        destino = pasta_midi()
        destino.mkdir(parents=True, exist_ok=True)
        saida = destino / f"{entrada.stem} ({modo}).mid"
        n = 2
        while saida.exists():
            saida = destino / f"{entrada.stem} ({modo}) {n}.mid"
            n += 1
        texto = rodar([sys.executable, str(AQUI / "midi.py"), str(entrada), str(saida), modo,
                       numero("confianca", 0.05, 0.95), numero("juncao", 0.05, 0.95),
                       numero("duracao", 20, 1000), numero("minimo", 20, 2000),
                       numero("maximo", 100, 5000), numero("bpm", 30, 300)])
    achado = re.search(r"NOTAS (\d+)", texto)
    return {"nome": saida.name, "notas": int(achado.group(1)) if achado else 0}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def enviar(self, codigo, corpo, tipo="application/json", extra=None):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def local(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORTA}", f"localhost:{PORTA}")

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if not self.local():
            return self.enviar(403, {"erro": "Acesso negado."})
        if url.path == "/":
            html = (AQUI / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self.enviar(200, html.encode(), "text/html; charset=utf-8")
        if q.get("t", [""])[0] != TOKEN:
            return self.enviar(403, {"erro": "Atualize a pagina."})
        if url.path == "/pasta":
            return self.enviar(200, pastas())
        if url.path == "/arquivos":
            pastas_audio = {PASTA, pasta_separada("voz"), pasta_separada("fundo")}
            lista = sorted((p for d in pastas_audio if d.is_dir() for p in d.iterdir()
                            if p.suffix.lower() in AUDIOS),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            return self.enviar(200, list(dict.fromkeys(p.name for p in lista)))
        if url.path == "/pegar":
            try:
                p = arquivo_seguro(q.get("nome", [""])[0])
            except RuntimeError as e:
                return self.enviar(404, {"erro": str(e)})
            return self.enviar(200, p.read_bytes(), "application/octet-stream",
                               {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(p.name)})
        self.enviar(404, {"erro": "Nao existe."})

    def do_POST(self):
        url = urlparse(self.path)
        if not self.local() or self.headers.get("X-Token") != TOKEN:
            return self.enviar(403, {"erro": "Atualize a pagina."})
        try:
            tamanho = int(self.headers.get("Content-Length", 0))
            if tamanho > 500 * 1024 * 1024:
                raise RuntimeError("Arquivo maior que 500 MB.")
            corpo = self.rfile.read(tamanho)
            if url.path == "/enviar":
                nome = Path(parse_qs(url.query)["nome"][0]).name
                nome = re.sub(r'[<>:"/\\|?*]', "_", nome)
                if Path(nome).suffix.lower() not in AUDIOS:
                    raise RuntimeError("Use WAV, MP3, M4A, FLAC ou OGG.")
                (PASTA / nome).write_bytes(corpo)
                return self.enviar(200, {"nome": nome})
            dados = json.loads(corpo or b"{}")
            if url.path == "/abrir":
                if hasattr(os, "startfile"):
                    os.startfile(pasta_midi() if dados.get("tipo") == "midi" else PASTA)
                return self.enviar(200, {})
            if url.path == "/pasta":
                with FILAS["pasta"]:
                    caminho = escolher_pasta() if dados.get("escolher") else dados.get("caminho", "")
                    if caminho:
                        salvar_pasta(caminho, CHAVES.get(dados.get("tipo"), "pasta"))
                return self.enviar(200, pastas())
            if url.path == "/baixar":
                with FILAS["baixar"]:
                    return self.enviar(200, {"nome": baixar(dados["link"].strip())})
            if url.path == "/separar":
                voz, fundo = separar(arquivo_seguro(dados["arquivo"]), dados.get("qualidade"))
                return self.enviar(200, {"voz": voz.name, "fundo": fundo.name})
            if url.path == "/midi":
                return self.enviar(200, converter(dados))
            self.enviar(404, {"erro": "Nao existe."})
        except Exception as e:
            self.enviar(400, {"erro": str(e)})


if __name__ == "__main__":
    PASTA.mkdir(parents=True, exist_ok=True)
    endereco = f"http://127.0.0.1:{PORTA}"
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", PORTA), Site)
    except OSError:
        webbrowser.open(endereco)
        sys.exit("O Piano Studio ja parece estar aberto.")
    print(f"Piano Studio em {endereco}\nDeixe esta janela aberta. Feche para encerrar.")
    if not os.environ.get("PIANO_SEM_NAVEGADOR"):
        threading.Timer(1, webbrowser.open, [endereco]).start()
    servidor.serve_forever()
