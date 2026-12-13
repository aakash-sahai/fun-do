"""Administrator-only labels for the exact session bank versions."""
from database.question_banks import QuestionBankStore

def session_bank_labels(database, truth_id, dare_id):
    store=QuestionBankStore(database)
    labels=[]
    for mode,key in (('Truth',truth_id),('Dare',dare_id)):
        bank=store.get_version(key)
        labels.append(f'{mode}: {bank.name} (v{bank.bank_version}) [{bank.external_bank_id}]')
    return '\n'.join(labels)
