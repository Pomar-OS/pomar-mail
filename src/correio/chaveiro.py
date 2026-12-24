"""Senhas do Correio: só no chaveiro do sistema, pelo Secret Service (org.freedesktop.secrets).

No Plasma 5.27 quem responde é o KWallet (kwalletd5 ≥ 5.97 implementa a API do Secret Service; o pam_kwallet5 abre a
carteira no login). O cliente é o python3-secretstorage (pacote do Ubuntu 24.04, com python3-jeepney): sessão
cifrada (dh-ietf1024-sha256-aes128-cbc-pkcs7), nada passa em texto claro no barramento.

Nunca: arquivo, log, linha de comando, variável de ambiente ou saída de teste. As mensagens de erro não levam a
senha. Para os testes: POMAR_CORREIO_CHAVEIRO=memoria guarda num dicionário do próprio processo (ou
`usar(Memoria())`).

Itens: atributos {application: pomar-correio, conta: <id>, tipo: imap|smtp|oauth2}.
"""
import os

APP = 'pomar-correio'


class SemChaveiro(Exception):
    """O chaveiro não está disponível (sem python3-secretstorage, sem serviço, ou carteira trancada recusada)."""


class Memoria:
    """Chaveiro de teste: só na memória do processo."""
    nome = 'memória (teste)'

    def __init__(self):
        self.itens = {}

    def gravar(self, conta, tipo, senha, rotulo=''):
        self.itens[(conta, tipo)] = senha

    def ler(self, conta, tipo):
        return self.itens.get((conta, tipo))

    def apagar(self, conta, tipo=None):
        for k in [k for k in self.itens if k[0] == conta and (tipo is None or k[1] == tipo)]:
            del self.itens[k]

    def disponivel(self):
        return True


class SecretService:
    """O chaveiro da sessão (KWallet ou gnome-keyring) pelo python3-secretstorage."""
    nome = 'Secret Service'

    def __init__(self, colecao=None):
        self._con = None
        self._colecao = colecao          # caminho D-Bus de uma coleção (testes na VM); padrão: a "login"/padrão

    def _col(self):
        try:
            import secretstorage
        except ImportError:
            raise SemChaveiro('Falta o pacote python3-secretstorage.') from None
        try:
            if self._con is None:
                self._con = secretstorage.dbus_init()
            if self._colecao:
                col = secretstorage.Collection(self._con, self._colecao)
            else:
                col = self._padrao(secretstorage)
            if col.is_locked():
                col.unlock()               # o KWallet pede a senha da carteira, se preciso
                if col.is_locked():
                    raise SemChaveiro('O chaveiro continua trancado.')
            return col
        except SemChaveiro:
            raise
        except Exception as e:             # sem serviço no barramento, recusado...
            raise SemChaveiro(f'Chaveiro indisponível ({type(e).__name__}).') from None

    def _padrao(self, ss):
        """A coleção 'default'; sem ela (KWallet sem carteira padrão), a primeira que existir; sem nenhuma, cria
        (o KWallet mostra o assistente dele para a carteira nova, uma vez só)."""
        try:
            col = ss.Collection(self._con)
            col.is_locked()
            return col
        except Exception:
            pass
        todas = list(ss.get_all_collections(self._con))
        for col in todas:
            if not col.is_locked():
                return col
        if todas:
            return todas[0]
        return ss.create_collection(self._con, 'Correio', 'default')

    @staticmethod
    def _attrs(conta, tipo=None):
        a = {'application': APP, 'conta': str(conta)}
        if tipo:
            a['tipo'] = tipo
        return a

    def gravar(self, conta, tipo, senha, rotulo=''):
        col = self._col()
        col.create_item(rotulo or f'Correio: {conta} ({tipo})', self._attrs(conta, tipo), senha.encode('utf-8'),
                        replace=True)

    def ler(self, conta, tipo):
        col = self._col()
        for it in col.search_items(self._attrs(conta, tipo)):
            if it.is_locked():
                it.unlock()
            return it.get_secret().decode('utf-8')
        return None

    def apagar(self, conta, tipo=None):
        col = self._col()
        for it in list(col.search_items(self._attrs(conta, tipo))):
            it.delete()

    def disponivel(self):
        try:
            self._col()
            return True
        except SemChaveiro:
            return False


_atual = []


def atual():
    if not _atual:
        _atual.append(Memoria() if os.environ.get('POMAR_CORREIO_CHAVEIRO') == 'memoria' else SecretService())
    return _atual[0]


def usar(backend):
    _atual[:] = [backend]
    return backend


def gravar(conta, tipo, senha, rotulo=''):
    atual().gravar(conta, tipo, senha, rotulo)


def ler(conta, tipo):
    return atual().ler(conta, tipo)


def apagar(conta, tipo=None):
    atual().apagar(conta, tipo)
