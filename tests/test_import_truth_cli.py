import pytest
from database.import_truth import main
from engine.truth_bank_loader import write_template

def test_cli_import(tmp_path,capsys):
    package=tmp_path/'truth.xlsx'
    db=tmp_path/'test.db'
    write_template(package,sample=True)
    main([str(package),'--db',str(db)])
    output=capsys.readouterr().out
    assert 'Questions: 2' in output
    assert 'Version: 1' in output
    assert db.exists()
    main([str(package),'--db',str(db)])
    assert capsys.readouterr().out==output

def test_cli_invalid_package(tmp_path,capsys):
    package=tmp_path/'bad.xlsx'
    package.write_bytes(b'invalid')
    db=tmp_path/'test.db'
    with pytest.raises(SystemExit) as exc:
        main([str(package),'--db',str(db)])
    assert exc.value.code==1
    assert 'Import failed:' in capsys.readouterr().err
    assert not db.exists()
