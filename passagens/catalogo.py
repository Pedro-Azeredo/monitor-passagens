"""Lugares que aparecem no painel e nomes usados pelas fontes de preço.

`tp` é o código de cidade da Travelpayouts (às vezes diferente do aeroporto).
"""

ORIGENS = {
    "GIG": ("Rio de Janeiro", "RIO"),
    "GRU": ("São Paulo", "SAO"),
    "VCP": ("Campinas", "CPQ"),
    "CNF": ("Belo Horizonte", "BHZ"),
    "BSB": ("Brasília", "BSB"),
    "VIX": ("Vitória", "VIX"),
    "CWB": ("Curitiba", "CWB"),
    "POA": ("Porto Alegre", "POA"),
    "SSA": ("Salvador", "SSA"),
    "REC": ("Recife", "REC"),
    "FOR": ("Fortaleza", "FOR"),
}
ORIGENS_INICIAIS = ["GIG", "GRU"]

# país: (nomes em outros idiomas, {aeroporto: (cidade, tp)})
PAISES = {
    "Portugal": (["Portugal"], {
        "LIS": ("Lisboa", "LIS"), "OPO": ("Porto", "OPO"), "FAO": ("Faro", "FAO"),
        "FNC": ("Funchal", "FNC"), "PDL": ("Ponta Delgada", "PDL")}),
    "Espanha": (["Spain", "España"], {
        "MAD": ("Madri", "MAD"), "BCN": ("Barcelona", "BCN"), "AGP": ("Málaga", "AGP"),
        "VLC": ("Valência", "VLC"), "SVQ": ("Sevilha", "SVQ")}),
    "Estados Unidos": (["United States", "USA", "EUA"], {
        "MIA": ("Miami", "MIA"), "JFK": ("Nova York", "NYC"), "MCO": ("Orlando", "ORL"),
        "FLL": ("Fort Lauderdale", "FLL"), "BOS": ("Boston", "BOS"),
        "IAD": ("Washington", "WAS"), "ATL": ("Atlanta", "ATL"), "ORD": ("Chicago", "CHI"),
        "LAX": ("Los Angeles", "LAX"), "SFO": ("São Francisco", "SFO"),
        "LAS": ("Las Vegas", "LAS"), "DFW": ("Dallas", "DFW"), "IAH": ("Houston", "HOU")}),
    "Irlanda": (["Ireland"], {
        "DUB": ("Dublin", "DUB"), "SNN": ("Shannon", "SNN"), "ORK": ("Cork", "ORK")}),
    "Reino Unido": (["United Kingdom", "UK"], {
        "LHR": ("Londres", "LON"), "MAN": ("Manchester", "MAN"), "EDI": ("Edimburgo", "EDI")}),
    "França": (["France"], {"CDG": ("Paris", "PAR"), "NCE": ("Nice", "NCE")}),
    "Itália": (["Italy", "Italia"], {
        "FCO": ("Roma", "ROM"), "MXP": ("Milão", "MIL"), "VCE": ("Veneza", "VCE")}),
    "Alemanha": (["Germany", "Deutschland"], {
        "FRA": ("Frankfurt", "FRA"), "MUC": ("Munique", "MUC"), "BER": ("Berlim", "BER")}),
    "Holanda": (["Netherlands", "Países Baixos"], {"AMS": ("Amsterdã", "AMS")}),
    "Suíça": (["Switzerland"], {"ZRH": ("Zurique", "ZRH"), "GVA": ("Genebra", "GVA")}),
    "Canadá": (["Canada"], {
        "YYZ": ("Toronto", "YTO"), "YUL": ("Montreal", "YMQ"), "YVR": ("Vancouver", "YVR")}),
    "México": (["Mexico"], {"MEX": ("Cidade do México", "MEX"), "CUN": ("Cancún", "CUN")}),
    "Argentina": (["Argentina"], {
        "EZE": ("Buenos Aires", "BUE"), "BRC": ("Bariloche", "BRC"), "USH": ("Ushuaia", "USH")}),
    "Chile": (["Chile"], {"SCL": ("Santiago", "SCL")}),
    "Uruguai": (["Uruguay"], {"MVD": ("Montevidéu", "MVD")}),
    "Peru": (["Peru", "Perú"], {"LIM": ("Lima", "LIM"), "CUZ": ("Cusco", "CUZ")}),
    "Colômbia": (["Colombia"], {"BOG": ("Bogotá", "BOG"), "CTG": ("Cartagena", "CTG")}),
    "Japão": (["Japan"], {"NRT": ("Tóquio", "TYO"), "KIX": ("Osaka", "OSA")}),
    "Tailândia": (["Thailand"], {"BKK": ("Bangkok", "BKK")}),
    "Emirados Árabes": (["United Arab Emirates", "Emirados Árabes Unidos"], {"DXB": ("Dubai", "DXB")}),
    "África do Sul": (["South Africa"], {
        "JNB": ("Joanesburgo", "JNB"), "CPT": ("Cidade do Cabo", "CPT")}),
    "Marrocos": (["Morocco"], {"CMN": ("Casablanca", "CAS")}),
}
DESTINOS_INICIAIS = ["LIS", "OPO", "MAD", "BCN", "MIA", "JFK", "MCO", "DUB"]

# Cidades que a Buser liga entre si (usado no trecho até o aeroporto de saída)
BUSER = {"RIO": "rio-de-janeiro-rj", "SAO": "sao-paulo-sp"}
CIDADE_TP = {"RIO": "Rio", "SAO": "São Paulo"}


def achar(codigo):
    """(cidade, país, tp) de um aeroporto de destino, ou None."""
    for pais, (_, aeroportos) in PAISES.items():
        if codigo in aeroportos:
            cidade, tp = aeroportos[codigo]
            return cidade, pais, tp
    return None


def pais_por_nome(nome):
    """Converte 'Spain' / 'Espanha' no nome usado no painel."""
    n = (nome or "").strip().lower()
    for pais, (outros, _) in PAISES.items():
        if n == pais.lower() or n in (o.lower() for o in outros):
            return pais
    return None


# Cor (sempre com texto branco por cima, contraste >= 4,5) e bandeira de cada país
VISUAL = {
    "Portugal": ("#9f1239", "pt"), "Espanha": ("#b45309", "es"), "Estados Unidos": ("#1d4ed8", "us"),
    "Irlanda": ("#15803d", "ie"), "Reino Unido": ("#4c1d95", "gb"), "França": ("#0e7490", "fr"),
    "Itália": ("#3f6212", "it"), "Alemanha": ("#44403c", "de"), "Holanda": ("#c2410c", "nl"),
    "Suíça": ("#be123c", "ch"), "Canadá": ("#b91c1c", "ca"), "México": ("#047857", "mx"),
    "Argentina": ("#0369a1", "ar"), "Chile": ("#7c2d12", "cl"), "Uruguai": ("#1e40af", "uy"),
    "Peru": ("#9d174d", "pe"), "Colômbia": ("#854d0e", "co"), "Japão": ("#be185d", "jp"),
    "Tailândia": ("#6d28d9", "th"), "Emirados Árabes": ("#065f46", "ae"),
    "África do Sul": ("#365314", "za"), "Marrocos": ("#881337", "ma"),
}

CIAS = {
    "TP": "TAP", "LA": "LATAM", "JJ": "LATAM", "G3": "GOL", "AD": "Azul", "IB": "Iberia", "UX": "Air Europa",
    "AA": "American", "DL": "Delta", "UA": "United", "B6": "JetBlue", "AF": "Air France", "KL": "KLM",
    "LH": "Lufthansa", "LX": "SWISS", "BA": "British Airways", "VS": "Virgin Atlantic", "AZ": "ITA Airways",
    "EI": "Aer Lingus", "CM": "Copa", "AV": "Avianca", "AM": "Aeromexico", "AC": "Air Canada", "TK": "Turkish",
    "EK": "Emirates", "QR": "Qatar", "ET": "Ethiopian", "AT": "Royal Air Maroc", "AR": "Aerolíneas Argentinas",
    "H2": "SKY", "JA": "JetSMART", "SN": "Brussels", "OS": "Austrian", "SK": "SAS", "MS": "EgyptAir",
    "DT": "TAAG", "SA": "South African", "FR": "Ryanair", "VY": "Vueling", "U2": "easyJet",
}
