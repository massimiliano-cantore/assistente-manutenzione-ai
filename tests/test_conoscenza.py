from app.conoscenza import CauseTecnici


def test_citazioni_e_soglia(tmp_path):
    c = CauseTecnici(tmp_path)
    r = c.registra("71010A", "non apre la serratura", "condensatore C12 gonfio", "sostituito C12", "Mario")
    assert r["citazioni_di_questa_causa"] == 1 and not r["certa"] and r["soglia"] == 3
    c.registra("71010A", "la serratura non si apre", "C12 condensatori gonfi", "", "Luca")
    c.registra("71010A", "non apre", "Condensatore C12 gonfio")
    c.registra("71010A", "non apre", "relè K1 incollato")
    c2 = CauseTecnici(tmp_path)                       # riletto dal file
    out = c2.cerca("71010a", "serratura non apre")
    assert out["cause"][0]["citazioni"] == 3 and out["cause"][0]["certa"]
    assert out["cause"][1]["causa"] == "relè K1 incollato" and not out["cause"][1]["certa"]
    assert c2.cerca("18100", "non apre")["cause"] == []
