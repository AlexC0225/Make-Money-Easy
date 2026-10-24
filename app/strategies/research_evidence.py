"""Explanations use the same unrounded values and parameters as evaluation."""
from operator import eq, ge, gt, le, lt


def condition(key, label, value, comparison, threshold, unit='數值'):
    passed = {'>': gt, '>=': ge, '<': lt, '<=': le, '=': eq}[comparison](value, threshold)
    return {'key': key, 'label': label, 'value': value, 'comparison': comparison,
            'threshold': threshold, 'unit': unit, 'passed': passed}


def research_evidence(conditions, risks):
    return {
        'version': '1', 'conditions': conditions,
        'invalidation': '任一入選條件不再成立、資料未涵蓋預期交易日、來源修正行情或策略版本變更時，須重新分析。',
        'risks': risks,
        'limitations': [
            '使用已儲存日線；收盤分析不代表能以該日收盤價成交，也不能驗證盤中走勢。',
            '價格調整方式尚未確認；除權息與資料修訂可能改變指標。',
            '僅涵蓋本次股票池，未消除歷史選樣與存活者偏差。',
            '條件符合不代表獲利機率，未提供目標價；跳空、流動性與交易成本仍會影響結果。',
        ],
    }
