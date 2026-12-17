"""Modello database del modulo Tesoreria (flusso di cassa di KM di Mare S.r.l.).

Fase 1: conti (banche, carte, prepagata), saldi noti, import degli estratti conto bancari (XML CBI),
movimenti, categorie e regole di classificazione.

- I movimenti arrivano solo dagli estratti conto: la banca è la fonte di verità per il passato.
- Antiduplicato: `impronta` univoca per conto = riferimento univoco della banca (`AcctSvcrRef`)
  quando presente, altrimenti hash dei dati del movimento + indice di occorrenza nel file.
- Saldi: saldo a fine giornata (data contabile). Dall'XML arriva il saldo di chiusura di ogni giorno
  con movimenti; carte e prepagata hanno solo saldi inseriti a mano.
- Importi `Numeric(14,2)`, letti come `Decimal`: mai float.

Fase 2: fotografie dello scadenzario fornitori Passcom ("da pagare"). Ogni import è una fotografia
delle scadenze aperte a una data; più file con la stessa data compongono la stessa fotografia (anno
contabile vecchio + nuovo a cavallo d'anno). Le scadenze sono identificate da `chiave` (codice
fornitore + protocollo + data scadenza + importo), stabile tra una fotografia e l'altra: abbinamenti
con la banca e pagamenti segnati a mano si legano alla chiave, non alla riga importata.
"""

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base

TIPI_CONTO = ("conto", "carta_credito", "prepagata", "cassa")
TIPI_CATEGORIA = ("entrata", "uscita", "neutra")
CAMPI_REGOLA = ("descrizione", "controparte")
OPERATORI_REGOLA = ("inizia", "contiene")
SEGNI_REGOLA = ("entrata", "uscita", "entrambi")
ORIGINI_SALDO = ("import", "manuale")
FORMATI_CARTA = ("amex", "bcc", "tasca")              # PDF degli estratti conto delle carte (tesoreria_carte_parser)
TIPI_RIGA_CARTA = ("spesa", "costo", "ricarica")     # costo = bollo, quote, commissioni della carta


class TesoreriaConto(Base):
    __tablename__ = "tesoreria_conti"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    codice        = Column(String(20), nullable=False, unique=True)     # es. '095081', 'AMEX'
    nome          = Column(String(100), nullable=False)
    banca         = Column(String(100), nullable=True)
    tipo          = Column(String(20), nullable=False)                  # TIPI_CONTO
    iban          = Column(String(34), nullable=True, unique=True)      # riconosce il conto dall'XML
    fido          = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    fido_scadenza = Column(Date, nullable=True)                         # NULL = sempre conteggiato
    ha_import     = Column(Boolean, nullable=False, default=False, server_default="false")
    # Carte di credito: testo dell'addebito nell'estratto conto bancario (riconosce il pagamento)
    testo_addebito = Column(String(100), nullable=True)
    giorno_addebito = Column(Integer, nullable=True)                    # carte: giorno del mese dell'addebito in banca
    # carte: formato dei PDF degli estratti conto da importare ('amex' | 'bcc' | 'tasca', FORMATI_CARTA)
    formato_estratto = Column(String(10), nullable=True, unique=True)
    colore        = Column(String(7), nullable=True)
    ordine        = Column(Integer, nullable=False, default=0, server_default="0")
    attivo        = Column(Boolean, nullable=False, default=True, server_default="true")
    note          = Column(Text, nullable=True)


class TesoreriaImport(Base):
    """Log degli import di estratti conto, con il file originale su disco."""
    __tablename__ = "tesoreria_import"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    conto_id        = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False)
    nome_file       = Column(String(255), nullable=False)
    sha256          = Column(String(64), nullable=False, index=True)
    percorso        = Column(String(500), nullable=True)
    data_da         = Column(Date, nullable=True)
    data_a          = Column(Date, nullable=True)
    n_movimenti     = Column(Integer, nullable=False, default=0, server_default="0")   # nel file
    n_nuovi         = Column(Integer, nullable=False, default=0, server_default="0")   # inseriti
    n_gia_presenti  = Column(Integer, nullable=False, default=0, server_default="0")
    n_saldi         = Column(Integer, nullable=False, default=0, server_default="0")
    avvisi          = Column(JSON, nullable=True)
    note            = Column(Text, nullable=True)
    utente_id       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaSaldo(Base):
    """Saldo a fine giornata di un conto. Uno per (conto, data)."""
    __tablename__ = "tesoreria_saldi"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    conto_id   = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False)
    data       = Column(Date, nullable=False)
    saldo      = Column(Numeric(14, 2), nullable=False)
    origine    = Column(String(10), nullable=False)                     # ORIGINI_SALDO
    import_id  = Column(Integer, ForeignKey("tesoreria_import.id", ondelete="SET NULL"), nullable=True)
    # saldo di una carta scritto dall'import del suo estratto conto PDF (importo dovuto alla chiusura)
    carte_import_id = Column(Integer, ForeignKey("tesoreria_carte_import.id", ondelete="SET NULL"), nullable=True)
    note       = Column(Text, nullable=True)
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("conto_id", "data", name="uq_tesoreria_saldo_conto_data"),)


class TesoreriaCategoria(Base):
    __tablename__ = "tesoreria_categorie"

    id                   = Column(Integer, primary_key=True, autoincrement=True)
    codice               = Column(String(40), nullable=False, unique=True)
    nome                 = Column(String(100), nullable=False)
    tipo                 = Column(String(10), nullable=False)           # TIPI_CATEGORIA
    colore               = Column(String(7), nullable=True)
    ordine               = Column(Integer, nullable=False, default=0, server_default="0")
    escludi_da_operativo = Column(Boolean, nullable=False, default=False, server_default="false")
    attivo               = Column(Boolean, nullable=False, default=True, server_default="true")


class TesoreriaRegola(Base):
    """Regola di classificazione: vince la prima (priorità più bassa) che corrisponde.

    Corrisponde se `campo` (descrizione o controparte) inizia con / contiene almeno uno di `valori`
    e, se `valori_anche` è valorizzato, lo stesso campo contiene anche almeno uno di quelli;
    `segno` limita a entrate o uscite. Confronto senza distinzione maiuscole/minuscole.
    """
    __tablename__ = "tesoreria_regole"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    categoria_id  = Column(Integer, ForeignKey("tesoreria_categorie.id", ondelete="CASCADE"), nullable=False)
    priorita      = Column(Integer, nullable=False)
    campo         = Column(String(15), nullable=False)                  # CAMPI_REGOLA
    operatore     = Column(String(10), nullable=False)                  # OPERATORI_REGOLA
    valori        = Column(JSON, nullable=False)                        # ["BOOKING", "THEFORK", ...]
    valori_anche  = Column(JSON, nullable=True)
    segno         = Column(String(10), nullable=False, default="entrambi", server_default="entrambi")
    attiva        = Column(Boolean, nullable=False, default=True, server_default="true")
    note          = Column(String(255), nullable=True)


class TesoreriaMovimento(Base):
    __tablename__ = "tesoreria_movimenti"

    id                = Column(Integer, primary_key=True, autoincrement=True)
    conto_id          = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False)
    # Import che ha inserito il movimento per primo: eliminandolo, il movimento sparisce.
    import_id         = Column(Integer, ForeignKey("tesoreria_import.id", ondelete="CASCADE"), nullable=True)
    data_contabile    = Column(Date, nullable=False)
    data_valuta       = Column(Date, nullable=True)
    importo           = Column(Numeric(14, 2), nullable=False)          # negativo = uscita
    descrizione       = Column(Text, nullable=False)                    # testo completo della banca
    controparte       = Column(String(200), nullable=True)              # solo il nome
    causale           = Column(Text, nullable=True)                     # solo la causale
    causale_abi       = Column(String(10), nullable=True)               # es. '48//00'
    riferimento_banca = Column(String(50), nullable=True)               # AcctSvcrRef
    impronta          = Column(String(80), nullable=False)
    categoria_id      = Column(Integer, ForeignKey("tesoreria_categorie.id", ondelete="SET NULL"), nullable=True)
    categoria_manuale = Column(Boolean, nullable=False, default=False, server_default="false")
    straordinario     = Column(Boolean, nullable=False, default=False, server_default="false")
    note              = Column(Text, nullable=True)
    # Bonifici da clienti: arrivo del soggiorno letto dalla causale (services/tesoreria_caparre.py) o inserito a mano.
    # arrivo_regola = regola che l'ha letto, 'manuale', 'escluso' (non è per un soggiorno) o NULL (non letto).
    arrivo            = Column(Date, nullable=True, index=True)
    arrivo_struttura  = Column(String(3), nullable=True)
    arrivo_regola     = Column(String(20), nullable=True)
    arrivo_manuale    = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at        = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("conto_id", "impronta", name="uq_tesoreria_movimento_impronta"),
        Index("ix_tesoreria_movimenti_conto_data", "conto_id", "data_contabile"),
        Index("ix_tesoreria_movimenti_categoria", "categoria_id"),
    )


class TesoreriaScadImport(Base):
    """Fotografia dello scadenzario fornitori Passcom (un file), con il file originale su disco."""
    __tablename__ = "tesoreria_scad_import"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    data_fotografia = Column(Date, nullable=False, index=True)          # default: data di stampa
    data_stampa     = Column(Date, nullable=True)
    # Anno contabile di Passcom = anno dell'ultima data di registrazione del file. Stessa data e stesso
    # anno contabile = stesso file riscaricato: il nuovo sostituisce il vecchio (con conferma).
    anno_contabile  = Column(Integer, nullable=True)
    nome_file       = Column(String(255), nullable=False)
    sha256          = Column(String(64), nullable=False, index=True)
    percorso        = Column(String(500), nullable=True)
    n_righe         = Column(Integer, nullable=False, default=0, server_default="0")
    totale          = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    scadenza_da     = Column(Date, nullable=True)
    scadenza_a      = Column(Date, nullable=True)
    avvisi          = Column(JSON, nullable=True)
    note            = Column(Text, nullable=True)
    utente_id       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaScadenza(Base):
    """Una scadenza aperta di una fotografia (riga di dettaglio dello scadenzario Passcom)."""
    __tablename__ = "tesoreria_scadenze"

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    import_id          = Column(Integer, ForeignKey("tesoreria_scad_import.id", ondelete="CASCADE"), nullable=False)
    chiave             = Column(String(160), nullable=False)
    data_scadenza      = Column(Date, nullable=False)
    tipo_pagamento     = Column(String(20), nullable=False)             # RIMESSA, RIC.BANC., ... o *PAREGGIO*
    pareggio           = Column(Boolean, nullable=False, default=False, server_default="false")
    tipo_documento     = Column(String(5), nullable=True)               # FR, NR, PG, ... (NULL per i pareggi)
    registro           = Column(String(5), nullable=True)               # registro IVA (1 Italia, 8 estero)
    numero_documento   = Column(String(30), nullable=True)
    data_documento     = Column(Date, nullable=True)
    data_registrazione = Column(Date, nullable=True)
    protocollo         = Column(String(40), nullable=True)
    codice_fornitore   = Column(String(20), nullable=False)             # es. '601.00073'
    fornitore          = Column(String(200), nullable=False)
    importo            = Column(Numeric(14, 2), nullable=False)         # note di credito e pareggi con segno
    descrizione        = Column(Text, nullable=True)                    # DESCRIZIONE TESTATA

    __table_args__ = (
        UniqueConstraint("import_id", "chiave", name="uq_tesoreria_scadenza_import_chiave"),
        Index("ix_tesoreria_scadenze_chiave", "chiave"),
        Index("ix_tesoreria_scadenze_fornitore", "codice_fornitore"),
    )


STATI_ABBINAMENTO = ("automatico", "proposto", "confermato", "scartato")


class TesoreriaAbbinamento(Base):
    """Abbinamento tra scadenze Passcom (per chiave) e movimenti bancari: una Ri.Ba. può pagare più
    fatture, un bonifico più fatture citate, e più addebiti dello stesso giorno un gruppo di scadenze.

    `automatico`/`proposto` sono ricalcolati a ogni import; `confermato`/`scartato` sono scelte
    dell'utente e non cambiano mai (uno scartato impedisce di riproporre le stesse coppie)."""
    __tablename__ = "tesoreria_abbinamenti"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    stato            = Column(String(12), nullable=False)               # STATI_ABBINAMENTO
    regola           = Column(String(20), nullable=False)               # riba, sdd, bonifico, manuale, ...
    nota             = Column(String(255), nullable=True)
    codice_fornitore = Column(String(20), nullable=False, index=True)
    fornitore        = Column(String(200), nullable=False)
    utente_id        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    confermato_at    = Column(DateTime(timezone=True), nullable=True)


class TesoreriaAbbinamentoScadenza(Base):
    """Scadenza di un abbinamento, con i dati copiati: restano anche quando la scadenza sparisce dalle
    fotografie successive (servono per i tempi di pagamento)."""
    __tablename__ = "tesoreria_abbinamento_scadenze"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    abbinamento_id   = Column(Integer, ForeignKey("tesoreria_abbinamenti.id", ondelete="CASCADE"), nullable=False)
    chiave           = Column(String(160), nullable=False, index=True)
    data_scadenza    = Column(Date, nullable=False)
    data_documento   = Column(Date, nullable=True)
    numero_documento = Column(String(30), nullable=True)
    tipo_pagamento   = Column(String(20), nullable=True)
    importo          = Column(Numeric(14, 2), nullable=False)

    __table_args__ = (UniqueConstraint("abbinamento_id", "chiave", name="uq_tesoreria_abb_scadenza"),)


class TesoreriaAbbinamentoMovimento(Base):
    __tablename__ = "tesoreria_abbinamento_movimenti"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    abbinamento_id = Column(Integer, ForeignKey("tesoreria_abbinamenti.id", ondelete="CASCADE"), nullable=False)
    movimento_id   = Column(Integer, ForeignKey("tesoreria_movimenti.id", ondelete="CASCADE"), nullable=False,
                            index=True)

    __table_args__ = (UniqueConstraint("abbinamento_id", "movimento_id", name="uq_tesoreria_abb_movimento"),)


class TesoreriaPagataManuale(Base):
    """Scadenza segnata pagata a mano (contanti, carta, compensazione: niente in conto corrente)."""
    __tablename__ = "tesoreria_pagate_manuali"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    chiave           = Column(String(160), nullable=False, unique=True)
    data_pagamento   = Column(Date, nullable=True)
    nota             = Column(String(255), nullable=True)
    codice_fornitore = Column(String(20), nullable=False)
    fornitore        = Column(String(200), nullable=False)
    data_scadenza    = Column(Date, nullable=False)
    data_documento   = Column(Date, nullable=True)
    numero_documento = Column(String(30), nullable=True)
    importo          = Column(Numeric(14, 2), nullable=False)
    utente_id        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaFornitoreBanca(Base):
    """Nome con cui un fornitore Passcom compare in banca, imparato dagli abbinamenti confermati."""
    __tablename__ = "tesoreria_fornitori_banca"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    codice_fornitore = Column(String(20), nullable=False)
    nome_banca       = Column(String(200), nullable=False)              # normalizzato (normalizza_nome)
    nome_originale   = Column(String(200), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("codice_fornitore", "nome_banca", name="uq_tesoreria_fornitore_banca"),)


TIPI_IMPEGNO = ("f24_dipendenti", "iva", "ires", "irap", "tassa_soggiorno", "tari", "tributo_fisso", "altro",
                "affitto", "mutuo", "ricorrente", "intervento", "carta", "compenso", "advertising")
FONTI_IMPEGNO = ("calendario", "piano", "avviso", "manuale")
STATI_IMPEGNO = ("stimato", "confermato", "pagato")
ABBINAMENTI_IMPEGNO = ("automatico", "proposto", "confermato", "scartato")


class TesoreriaImpegno(Base):
    """Uscita futura certa o stimata (Fase 3): oggi calendario fiscale, poi affitti, mutuo, interventi.

    `codice` identifica la scadenza tra una generazione e l'altra: generando di nuovo si aggiornano solo
    stima e base di calcolo, mai `importo_confermato` né una data spostata a mano (`data_manuale`).
    `coperto_altri` (stima degli altri crediti degli F24) e `coperto_credito` (simulazione del credito IVA) sono
    ricalcolati; da pagare in banca = importo − coperti. `senza_credito` (scelta dell'utente): lo studio paga questo F24
    senza usare il credito IVA, che passa agli F24 successivi (gli altri crediti restano)."""
    __tablename__ = "tesoreria_impegni"

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    codice             = Column(String(80), nullable=False, unique=True)   # es. 'f24_dipendenti:2026-10'
    tipo               = Column(String(20), nullable=False, index=True)    # TIPI_IMPEGNO
    fonte              = Column(String(12), nullable=False)                # FONTI_IMPEGNO
    descrizione        = Column(String(200), nullable=False)
    competenza         = Column(String(20), nullable=True)                 # '2026-10', '2026-T3', '2026'
    data_scadenza      = Column(Date, nullable=False, index=True)
    data_manuale       = Column(Boolean, nullable=False, default=False, server_default="false")
    importo_stimato    = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    importo_confermato = Column(Numeric(14, 2), nullable=True)             # vince sulla stima
    base_stima         = Column(String(255), nullable=True)                # da dove viene la stima
    compensabile       = Column(Boolean, nullable=False, default=True, server_default="true")
    coperto_credito    = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    coperto_altri      = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")   # F24: 1701, 1704, 1631...
    senza_credito      = Column(Boolean, nullable=False, default=False, server_default="false")
    stato              = Column(String(12), nullable=False, default="stimato", server_default="stimato")  # STATI_IMPEGNO
    movimento_id       = Column(Integer, ForeignKey("tesoreria_movimenti.id", ondelete="SET NULL"), nullable=True,
                                index=True)
    abbinamento        = Column(String(12), nullable=True)                 # ABBINAMENTI_IMPEGNO
    nota               = Column(String(255), nullable=True)
    utente_id          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


STATI_INTERVENTO = ("idea", "approvato", "ordinato", "fatturato", "pagato")


class TesoreriaContrattoAffitto(Base):
    """Affitto di una struttura: canone annuo IVA inclusa e nomi con cui la controparte compare in banca."""
    __tablename__ = "tesoreria_contratti_affitto"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    codice         = Column(String(10), nullable=False, unique=True)     # 'DPH', 'CLB', 'INT'
    controparte    = Column(String(200), nullable=False)
    nomi_banca     = Column(JSON, nullable=False, default=list)          # es. S.N.C. e la vecchia S.A.S.
    canone_annuo   = Column(Numeric(14, 2), nullable=False)
    note           = Column(String(255), nullable=True)
    attivo         = Column(Boolean, nullable=False, default=True, server_default="true")


class TesoreriaRataAffitto(Base):
    """Rata pianificata: data e percentuale del canone dell'anno di competenza, modificabili da Admin."""
    __tablename__ = "tesoreria_rate_affitto"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    contratto_id    = Column(Integer, ForeignKey("tesoreria_contratti_affitto.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    anno_competenza = Column(Integer, nullable=False)
    data_prevista   = Column(Date, nullable=False)
    percentuale     = Column(Numeric(9, 6), nullable=False)
    # Percentuale scritta a mano dopo l'inserimento: da ultima rata non chiude il 100% (il resto è da pianificare)
    percentuale_fissa = Column(Boolean, nullable=False, default=False, server_default="false")
    # Importo fisso in euro: se valorizzato la percentuale è derivata dal canone (non cambia l'importo se cambia il canone)
    importo         = Column(Numeric(14, 2), nullable=True)
    nota            = Column(String(255), nullable=True)


class TesoreriaRataMutuo(Base):
    """Rata del piano di ammortamento della banca. `importo` esclude le spese, addebitate a parte nella stessa rata."""
    __tablename__ = "tesoreria_rate_mutuo"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    finanziamento  = Column(String(30), nullable=False)
    numero         = Column(Integer, nullable=False)
    data_scadenza  = Column(Date, nullable=False)
    capitale       = Column(Numeric(14, 2), nullable=False)
    interessi      = Column(Numeric(14, 2), nullable=False)
    importo        = Column(Numeric(14, 2), nullable=False)
    spese          = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    residuo        = Column(Numeric(14, 2), nullable=True)
    pagata_il      = Column(Date, nullable=True)

    __table_args__ = (UniqueConstraint("finanziamento", "numero", name="uq_tesoreria_rata_mutuo"),)


class TesoreriaRicorrente(Base):
    """Uscita ricorrente fuori dallo scadenzario (assicurazioni, canone RAI, SIAE). La categoria serve al blocco C
    per togliere questi importi dalla stima storica."""
    __tablename__ = "tesoreria_ricorrenti"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    descrizione  = Column(String(200), nullable=False)
    categoria_id = Column(Integer, ForeignKey("tesoreria_categorie.id", ondelete="RESTRICT"), nullable=False)
    importo      = Column(Numeric(14, 2), nullable=False)
    giorno       = Column(Integer, nullable=False, default=1)
    mesi         = Column(JSON, nullable=False, default=list)            # [1, 7]
    data_da      = Column(Date, nullable=True)
    data_a       = Column(Date, nullable=True)
    nota         = Column(String(255), nullable=True)
    attivo       = Column(Boolean, nullable=False, default=True, server_default="true")


class TesoreriaIntervento(Base):
    """Intervento straordinario: entra in previsione solo se incluso e con importo e almeno una rata."""
    __tablename__ = "tesoreria_interventi"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    descrizione     = Column(String(200), nullable=False)
    struttura_code  = Column(String(10), nullable=True)
    fornitore       = Column(String(200), nullable=True)
    importo_stimato = Column(Numeric(14, 2), nullable=True)
    stato           = Column(String(12), nullable=False, default="idea", server_default="idea")  # STATI_INTERVENTO
    inclusa_in_previsione = Column(Boolean, nullable=False, default=False, server_default="false")
    nota            = Column(String(255), nullable=True)
    anno            = Column(Integer, nullable=True)       # anno alberghiero (1/10–30/9, anno di fine)


class TesoreriaRataIntervento(Base):
    """Pagamento previsto di un intervento: data e percentuale della stima. L'ultima per data chiude sempre il 100%."""
    __tablename__ = "tesoreria_rate_intervento"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    intervento_id = Column(Integer, ForeignKey("tesoreria_interventi.id", ondelete="CASCADE"), nullable=False, index=True)
    data_prevista = Column(Date, nullable=False)
    percentuale   = Column(Numeric(9, 6), nullable=False)


VOCI_COMPENSO = ("marchio", "amministratori")


class TesoreriaCompenso(Base):
    """Compenso dei soci deciso per un anno: importo netto, quello che esce dalla banca. Nessuna stima automatica."""
    __tablename__ = "tesoreria_compensi"
    __table_args__ = (UniqueConstraint("voce", "anno_competenza", name="uq_tesoreria_compenso_voce_anno"),)

    id              = Column(Integer, primary_key=True, autoincrement=True)
    voce            = Column(String(20), nullable=False)                 # VOCI_COMPENSO
    anno_competenza = Column(Integer, nullable=False)
    importo         = Column(Numeric(14, 2), nullable=False)
    nota            = Column(String(255), nullable=True)


class TesoreriaRataCompenso(Base):
    """Pagamento previsto di un compenso: data e percentuale. L'ultima per data chiude il 100%, se non è già pagata."""
    __tablename__ = "tesoreria_rate_compenso"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    compenso_id   = Column(Integer, ForeignKey("tesoreria_compensi.id", ondelete="CASCADE"), nullable=False, index=True)
    data_prevista = Column(Date, nullable=False)
    percentuale   = Column(Numeric(9, 6), nullable=False)


class TesoreriaAdvertising(Base):
    """Spesa pubblicitaria pagata con carta (Google, Meta) decisa per un anno alberghiero (`anno` = anno di fine:
    2026 = ottobre 2025 – settembre 2026). L'ultimo mese della stagione inserito chiude il totale."""
    __tablename__ = "tesoreria_advertising"

    id       = Column(Integer, primary_key=True, autoincrement=True)
    anno     = Column(Integer, nullable=False, unique=True)
    conto_id = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False)   # carta su cui viene addebitata
    totale   = Column(Numeric(14, 2), nullable=False)
    nota     = Column(String(255), nullable=True)


class TesoreriaAdvertisingMese(Base):
    """Spesa di un mese: esce dalla banca con l'addebito della carta del mese dopo."""
    __tablename__ = "tesoreria_advertising_mesi"
    __table_args__ = (UniqueConstraint("advertising_id", "mese", name="uq_tesoreria_advertising_mese"),)

    id             = Column(Integer, primary_key=True, autoincrement=True)
    advertising_id = Column(Integer, ForeignKey("tesoreria_advertising.id", ondelete="CASCADE"), nullable=False, index=True)
    mese           = Column(Integer, nullable=False)
    importo        = Column(Numeric(14, 2), nullable=False)


class TesoreriaPrevisioneSalvata(Base):
    """Fotografia di una previsione, da confrontare con il reale nella Fase 4."""
    __tablename__ = "tesoreria_previsioni_salvate"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    data_riferimento = Column(Date, nullable=False)
    nota             = Column(String(255), nullable=True)
    dati             = Column(JSON, nullable=False)                    # risposta completa di GET /previsione
    utente_id        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaInterventoScadenza(Base):
    """Fattura dello scadenzario collegata a un intervento: riduce la stima dell'intervento di quell'importo.
    Per chiave, con i dati copiati: resta anche quando la scadenza sparisce dalle fotografie."""
    __tablename__ = "tesoreria_intervento_scadenze"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    intervento_id    = Column(Integer, ForeignKey("tesoreria_interventi.id", ondelete="CASCADE"), nullable=False, index=True)
    chiave           = Column(String(160), nullable=False, unique=True)
    fornitore        = Column(String(200), nullable=False)
    data_scadenza    = Column(Date, nullable=False)
    numero_documento = Column(String(30), nullable=True)
    importo          = Column(Numeric(14, 2), nullable=False)
    modalita_pagamento = Column(String(12), nullable=True)   # MODALITA di services/tesoreria_spese_straordinarie
    data_pagamento   = Column(Date, nullable=True)           # giorno dell'addebito in banca


class TesoreriaInterventoMovimento(Base):
    """Pagamento in banca collegato a una spesa straordinaria (acconti, saldi senza fattura collegata): riduce la
    stima della spesa. Il movimento viene segnato `straordinario`; `era_straordinario` ricorda com'era prima."""
    __tablename__ = "tesoreria_intervento_movimenti"

    id                = Column(Integer, primary_key=True, autoincrement=True)
    intervento_id     = Column(Integer, ForeignKey("tesoreria_interventi.id", ondelete="CASCADE"), nullable=False, index=True)
    movimento_id      = Column(Integer, ForeignKey("tesoreria_movimenti.id", ondelete="CASCADE"), nullable=False, unique=True)
    importo           = Column(Numeric(14, 2), nullable=False)          # positivo (uscita)
    era_straordinario = Column(Boolean, nullable=False, default=False)


# ── Fase 5: fatture elettroniche ricevute (ZIP scaricati dal portale AdE) ──────

class TesoreriaFattureImport(Base):
    """Un caricamento di ZIP di fatture ricevute, con il file originale su disco."""
    __tablename__ = "tesoreria_fatture_import"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    nome_file     = Column(String(255), nullable=False)
    sha256        = Column(String(64), nullable=False, index=True)
    percorso      = Column(String(500), nullable=True)
    n_file        = Column(Integer, nullable=False, default=0, server_default="0")   # fatture nello ZIP
    n_nuove       = Column(Integer, nullable=False, default=0, server_default="0")
    n_presenti    = Column(Integer, nullable=False, default=0, server_default="0")   # già importate prima
    n_errori      = Column(Integer, nullable=False, default=0, server_default="0")
    ricezione_da  = Column(Date, nullable=True)
    ricezione_a   = Column(Date, nullable=True)
    errori        = Column(JSON, nullable=True)                     # [{file, motivo}]
    avvisi        = Column(JSON, nullable=True)
    note          = Column(Text, nullable=True)
    utente_id     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaFattura(Base):
    """Una fattura ricevuta. `impronta` = 'SDI:{idfile}' (o sha256 del contenuto senza metaDato):
    ricaricare uno ZIP sovrapposto non crea doppioni. `import_id` = import che l'ha inserita per primo."""
    __tablename__ = "tesoreria_fatture"

    id                    = Column(Integer, primary_key=True, autoincrement=True)
    import_id             = Column(Integer, ForeignKey("tesoreria_fatture_import.id", ondelete="CASCADE"), nullable=False, index=True)
    impronta              = Column(String(80), nullable=False, unique=True)
    id_sdi                = Column(String(30), nullable=True)
    nome_file             = Column(String(255), nullable=False)
    data_ricezione        = Column(DateTime(timezone=True), nullable=True, index=True)
    cedente_paese         = Column(String(2), nullable=True)
    cedente_piva          = Column(String(30), nullable=True, index=True)
    cedente_cf            = Column(String(30), nullable=True)
    cedente_denominazione = Column(String(200), nullable=False)
    tipo_documento        = Column(String(4), nullable=False)       # TD01, TD04 nota di credito, TD24 differita…
    numero                = Column(String(40), nullable=False)
    data_documento        = Column(Date, nullable=False)
    divisa                = Column(String(3), nullable=False, default="EUR", server_default="EUR")
    totale                = Column(Numeric(14, 2), nullable=False)  # come nel file (note di credito positive)
    totale_calcolato      = Column(Boolean, nullable=False, default=False, server_default="false")
    imponibile            = Column(Numeric(14, 2), nullable=False)
    imposta               = Column(Numeric(14, 2), nullable=False)
    ritenuta              = Column(Numeric(14, 2), nullable=True)   # ritenuta d'acconto (parcelle)
    causale               = Column(Text, nullable=True)
    fatture_collegate     = Column(JSON, nullable=True)
    n_ddt                 = Column(Integer, nullable=False, default=0, server_default="0")
    ha_allegati           = Column(Boolean, nullable=False, default=False, server_default="false")
    xml                   = Column(Text, nullable=False)            # senza Allegati
    created_at            = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_tesoreria_fatture_doc", "cedente_piva", "numero", "data_documento"),
    )

    @property
    def autofattura(self) -> bool:
        from app.services.tesoreria_fatture_parser import TIPI_AUTOFATTURA
        return self.tipo_documento in TIPI_AUTOFATTURA

    @property
    def nota_credito(self) -> bool:
        from app.services.tesoreria_fatture_parser import TIPI_NOTA_CREDITO
        return self.tipo_documento in TIPI_NOTA_CREDITO


class TesoreriaFatturaPdf(Base):
    """PDF della fattura originale di un fornitore estero, allegato alla sua autofattura (TD17–19, v4.57.0): lo studio
    manda allo SDI solo l'autofattura, il PDF vero (Google, Meta…) lo carica l'utente. File in {dir}/fatture_estere/."""
    __tablename__ = "tesoreria_fatture_pdf"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    fattura_id  = Column(Integer, ForeignKey("tesoreria_fatture.id", ondelete="CASCADE"), nullable=False, index=True)
    nome_file   = Column(String(255), nullable=False)
    sha256      = Column(String(64), nullable=False, unique=True)
    percorso    = Column(String(500), nullable=False)
    dimensione  = Column(Integer, nullable=False, default=0, server_default="0")
    abbinamento = Column(String(12), nullable=False, default="automatico", server_default="automatico")  # o manuale
    utente_id   = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaFatturaIva(Base):
    """Riepilogo IVA di una fattura (una riga per aliquota/natura, `DatiRiepilogo`)."""
    __tablename__ = "tesoreria_fatture_iva"

    id                    = Column(Integer, primary_key=True, autoincrement=True)
    fattura_id            = Column(Integer, ForeignKey("tesoreria_fatture.id", ondelete="CASCADE"), nullable=False, index=True)
    aliquota              = Column(Numeric(6, 2), nullable=False)
    natura                = Column(String(10), nullable=True)
    imponibile            = Column(Numeric(14, 2), nullable=False)
    imposta               = Column(Numeric(14, 2), nullable=False)
    esigibilita           = Column(String(1), nullable=True)
    riferimento_normativo = Column(String(100), nullable=True)


class TesoreriaFatturaScadenza(Base):
    """Rata di pagamento di una fattura (`DatiPagamento/DettaglioPagamento`)."""
    __tablename__ = "tesoreria_fatture_scadenze"

    id            = Column(Integer, primary_key=True, autoincrement=True)
    fattura_id    = Column(Integer, ForeignKey("tesoreria_fatture.id", ondelete="CASCADE"), nullable=False, index=True)
    numero_rata   = Column(Integer, nullable=False)
    condizioni    = Column(String(4), nullable=True)
    modalita      = Column(String(4), nullable=True)
    data_scadenza = Column(Date, nullable=True, index=True)
    importo       = Column(Numeric(14, 2), nullable=True)
    iban          = Column(String(34), nullable=True)


class TesoreriaFornitorePiva(Base):
    """Partita IVA del cedente ↔ codice fornitore Passcom, imparato dalle fatture trovate nello scadenzario
    (Passcom non ha la partita IVA). Resta anche quando le scadenze escono dalle fotografie."""
    __tablename__ = "tesoreria_fornitori_piva"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    piva             = Column(String(30), nullable=False, unique=True)
    codice_fornitore = Column(String(20), nullable=False, index=True)
    fornitore        = Column(String(200), nullable=False)
    updated_at       = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TesoreriaDocumentoFiscale(Base):
    """Documento fiscale caricato in PDF (dichiarazioni IVA/Redditi SC/IRAP, avvisi TARI): letto, confermato e
    archiviato con l'esito (registro). Stati: da_confermare (letto con certezza), da_verificare (non riconosciuto o
    lettura non sicura → Claude, skill /documenti-fiscali), archiviato."""
    __tablename__ = "tesoreria_documenti_fiscali"

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    nome_file          = Column(String(255), nullable=False)
    percorso           = Column(String(500), nullable=False)        # relativo a storage_dir()
    sha256             = Column(String(64), nullable=False)
    firma              = Column(String(64), nullable=False, unique=True)   # testo senza la riga dello scaricamento
    tipo               = Column(String(20), nullable=False)           # iva | redditi_sc | irap | tari | f24 | f23 | sconosciuto
    descrizione        = Column(String(255), nullable=False)
    anno_imposta       = Column(Integer, nullable=True)
    data_presentazione = Column(Date, nullable=True)
    quadro             = Column(String(20), nullable=True)
    valori             = Column(JSON, nullable=True)
    stato              = Column(String(20), nullable=False)
    motivo             = Column(Text, nullable=True)                 # perché è da verificare
    esito              = Column(JSON, nullable=True)                 # cosa è stato inserito: [{campo, prima, dopo}], note
    utente_id          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    archiviato_at      = Column(DateTime(timezone=True), nullable=True)


# ── Estratti conto dei fornitori (v4.43.0) ──────────────────────────────────────

class TesoreriaMovimentoFornitore(Base):
    """Scelta a mano del fornitore di un pagamento in banca per l'estratto conto: `piva` = fornitore (partita IVA o
    codice fiscale delle sue fatture), NULL = nessun fornitore (es. un pagamento attribuito per nome a torto)."""
    __tablename__ = "tesoreria_movimenti_fornitore"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    movimento_id = Column(Integer, ForeignKey("tesoreria_movimenti.id", ondelete="CASCADE"), nullable=False, unique=True)
    piva         = Column(String(30), nullable=True, index=True)
    utente_id    = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TesoreriaEstrattoNota(Base):
    """Nota scritta a mano su una riga dell'estratto conto di un fornitore. `chiave` = riga ('F:{impronta fattura}',
    'M:{id movimento}', 'P:{chiave pagata a mano}')."""
    __tablename__ = "tesoreria_estratto_note"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    chiave     = Column(String(200), nullable=False, unique=True)
    piva       = Column(String(30), nullable=False, index=True)
    nota       = Column(Text, nullable=False)
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TesoreriaContanti(Base):
    """Uscita di contante della Cassa di Corrispettivi (`cassa_movimenti`, rettifica negativa) che paga un fornitore.
    Il dato del pagamento resta in Cassa (data, importo): qui solo il collegamento. Cancellata l'uscita, cade anche il
    collegamento (CASCADE) e le fatture tornano aperte."""
    __tablename__ = "tesoreria_contanti"

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    cassa_movimento_id = Column(Integer, ForeignKey("cassa_movimenti.id", ondelete="CASCADE"), nullable=False, unique=True)
    piva               = Column(String(30), nullable=False, index=True)
    fornitore          = Column(String(200), nullable=False)
    # pagato con scontrino, nessuna fattura elettronica attesa: nell'estratto del fornitore il documento è lo scontrino
    scontrino          = Column(Boolean, nullable=False, default=False, server_default="false")
    utente_id          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaContantiScadenza(Base):
    """Scadenza (Passcom) o rata di una fattura elettronica ('XML:…') pagata con un'uscita di contante (dati copiati)."""
    __tablename__ = "tesoreria_contanti_scadenze"

    id               = Column(Integer, primary_key=True, autoincrement=True)
    contanti_id      = Column(Integer, ForeignKey("tesoreria_contanti.id", ondelete="CASCADE"), nullable=False, index=True)
    chiave           = Column(String(160), nullable=False, unique=True)
    codice_fornitore = Column(String(20), nullable=True)
    numero_documento = Column(String(40), nullable=True)
    data_documento   = Column(Date, nullable=True)
    data_scadenza    = Column(Date, nullable=True)
    importo          = Column(Numeric(14, 2), nullable=False)


class TesoreriaEstrattoChiusura(Base):
    """Anno dell'estratto conto di un fornitore che riparte da zero: il saldo degli anni precedenti è considerato
    chiuso (riga di chiusura al 31/12 dell'anno prima). Scelta a mano, es. vecchie fatture pagate senza traccia."""
    __tablename__ = "tesoreria_estratto_chiusure"
    __table_args__ = (UniqueConstraint("piva", "anno", name="uq_tesoreria_estratto_chiusura"),)

    id         = Column(Integer, primary_key=True, autoincrement=True)
    piva       = Column(String(30), nullable=False)
    anno       = Column(Integer, nullable=False)
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaEstrattoCheck(Base):
    """Modalità Check dell'estratto di un fornitore: riga barrata (`barrata` True) o tolta dal pareggio automatico
    (False) a mano. `chiave` come le note ('F:{impronta}', 'M:{id}', 'S:{id}', 'A:{data}'…)."""
    __tablename__ = "tesoreria_estratto_check"
    __table_args__ = (UniqueConstraint("piva", "chiave", name="uq_tesoreria_estratto_check"),)

    id         = Column(Integer, primary_key=True, autoincrement=True)
    piva       = Column(String(30), nullable=False)
    chiave     = Column(String(200), nullable=False)
    barrata    = Column(Boolean, nullable=False)
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())



# ── Estratti conto delle carte (PDF Amex, BCC, prepagata TASCA) ─────────────────

class TesoreriaCartaImport(Base):
    """Import di un estratto conto PDF di una carta, con il file originale su disco. Le singole spese servono agli
    estratti conto dei fornitori: in banca resta l'addebito mensile (unico movimento, contato nel consuntivo)."""
    __tablename__ = "tesoreria_carte_import"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    conto_id       = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False)
    formato        = Column(String(10), nullable=False)                 # amex | bcc | tasca
    nome_file      = Column(String(255), nullable=False)
    sha256         = Column(String(64), nullable=False, index=True)
    percorso       = Column(String(500), nullable=True)
    data_chiusura  = Column(Date, nullable=True)                        # NULL per la lista movimenti della prepagata
    periodo_da     = Column(Date, nullable=True)
    periodo_a      = Column(Date, nullable=True)
    importo_dovuto = Column(Numeric(14, 2), nullable=True)              # addebitato in banca (carte di credito)
    data_addebito  = Column(Date, nullable=True)
    n_righe        = Column(Integer, nullable=False, default=0, server_default="0")
    n_nuove        = Column(Integer, nullable=False, default=0, server_default="0")
    n_gia_presenti = Column(Integer, nullable=False, default=0, server_default="0")
    totale_spese   = Column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    avvisi         = Column(JSON, nullable=True)
    note           = Column(Text, nullable=True)
    utente_id      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaCartaSpesa(Base):
    """Riga di un estratto conto di carta. `importo` > 0 = uscita (spesa, costo della carta), < 0 = entrata
    (accredito, storno, ricarica della prepagata). `impronta` unica per conto: lo stesso movimento in due file (liste
    della prepagata che si sovrappongono, stesso PDF caricato due volte) entra una volta sola."""
    __tablename__ = "tesoreria_carte_spese"
    __table_args__ = (UniqueConstraint("conto_id", "impronta", name="uq_tesoreria_carte_spese_impronta"),)

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    conto_id           = Column(Integer, ForeignKey("tesoreria_conti.id"), nullable=False, index=True)
    import_id          = Column(Integer, ForeignKey("tesoreria_carte_import.id", ondelete="CASCADE"), nullable=False,
                                index=True)
    data_operazione    = Column(Date, nullable=False)
    data_registrazione = Column(Date, nullable=True)
    descrizione        = Column(String(300), nullable=False)
    importo            = Column(Numeric(14, 2), nullable=False)
    importo_valuta     = Column(Numeric(14, 2), nullable=True)          # spese in valuta estera (es. 20,00 USD)
    valuta             = Column(String(3), nullable=True)
    tipo               = Column(String(10), nullable=False)             # TIPI_RIGA_CARTA: spesa | costo | ricarica
    carta              = Column(String(60), nullable=True)              # es. '3840 SCOLA ELISA' (BCC ha più carte)
    impronta           = Column(String(64), nullable=False)


class TesoreriaCartaSpesaFornitore(Base):
    """Fornitore di una spesa con carta scelto a mano: `piva` = fornitore (partita IVA o codice fiscale delle sue
    fatture), NULL = "Nessun fornitore (scontrino)": la spesa esce dalla lista da assegnare; '' = "Non è suo"
    dall'estratto del fornitore: la spesa torna da assegnare e l'attribuzione automatica non la riprende."""
    __tablename__ = "tesoreria_carte_spese_fornitore"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    spesa_id   = Column(Integer, ForeignKey("tesoreria_carte_spese.id", ondelete="CASCADE"), nullable=False, unique=True)
    piva       = Column(String(30), nullable=True, index=True)
    # spesa documentata da scontrino (nessuna fattura): True/False scelto a mano, NULL = come il nome in carta
    scontrino  = Column(Boolean, nullable=True)
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TesoreriaCartaNome(Base):
    """Nome in carta imparato (`nome_carta()` della descrizione, es. 'RIMINI HFB ECO RIMINI ITA' = Ikea): tutte le spese
    con quel nome vanno al fornitore `piva`; NULL = scontrini senza fornitore (es. bar, farmacia)."""
    __tablename__ = "tesoreria_carte_nomi"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    nome       = Column(String(100), nullable=False, unique=True)
    piva       = Column(String(30), nullable=True)
    # «di solito scontrino» (supermercati, piccoli negozi): spese al fornitore ma senza fattura, salvo una fattura di
    # pari importo nella finestra
    scontrino  = Column(Boolean, nullable=False, default=False, server_default="false")
    esempio    = Column(String(300), nullable=True)                     # descrizione originale di una spesa
    utente_id  = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TesoreriaIsaValore(Base):
    """Rilevazione dati ISA per lo studio (scheda ISA): valore inserito a mano per una voce di un anno e di una
    struttura. Sulle voci calcolate (presenze, giorni, tassa, vendite…) è una correzione che sostituisce il calcolo;
    sulle voci solo manuali (presenze gratuite, bambini, presenze ISTAT) è il dato. Riga assente = calcolo."""
    __tablename__ = "tesoreria_isa_valori"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    anno           = Column(Integer, nullable=False)
    struttura_code = Column(String(3), nullable=False)                 # DPH | CLB | INT
    voce           = Column(String(40), nullable=False)                # VOCI di services/tesoreria_isa.py
    valore         = Column(Numeric(14, 2), nullable=False)
    updated_at     = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("anno", "struttura_code", "voce", name="uq_tesoreria_isa_valore"),)


class TesoreriaIsaVersamento(Base):
    """Versamento della tassa di soggiorno assegnato a mano a una struttura per l'ISA (la banca non sempre scrive
    l'hotel nella causale). `struttura_code` NULL = versamento di un'altra stagione, escluso dal conteggio."""
    __tablename__ = "tesoreria_isa_versamenti"

    id             = Column(Integer, primary_key=True, autoincrement=True)
    movimento_id   = Column(Integer, ForeignKey("tesoreria_movimenti.id", ondelete="CASCADE"), nullable=False, unique=True)
    struttura_code = Column(String(3), nullable=True)
    updated_at     = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
