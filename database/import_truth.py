"""Import a Truth question bank into the configured SQLite database."""
import argparse
from pathlib import Path
from config import DB_PATH
from database.initialize_v4 import initialize_v4
from database.connection import make_engine
from database.repository import Database
from database.question_banks import QuestionBankStore
from engine.truth_bank_loader import load_truth_bank

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path,help='Truth XLSX or ZIP')
    parser.add_argument('--db',type=Path,default=DB_PATH)
    args=parser.parse_args(argv)
    engine=None
    try:
        load_truth_bank(args.package)
        engine=make_engine(initialize_v4(args.db))
        database=Database(engine)
        store=QuestionBankStore(database)
        key=store.import_truth(args.package)
        loaded=store.loaded_bank(key)
        with database.transaction() as tx:
            version=tx.require(tx.models.QuestionBank,key).bank_version
        print(f'Database: {args.db}')
        print(f'Bank: {loaded.bank.bank_name} ({loaded.bank.bank_id})')
        print(f'Internal Bank ID: {key}')
        print(f'Version: {version}')
        print(f'Questions: {len(loaded.bank.questions)}')
        for q in loaded.bank.questions:
            print(f'{q.code}: {q.prompt}')
    except (ValueError,RuntimeError,OSError) as exc:
        parser.exit(1,f'Import failed: {exc}\n')
    finally:
        if engine is not None:
            engine.dispose()

if __name__=='__main__':
    main()
