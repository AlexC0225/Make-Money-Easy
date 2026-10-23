"""Versioned performance definitions, recorded once with each new experiment."""

from math import sqrt
from statistics import mean, pstdev


def build_performance_report(result: dict) -> dict:
    curve = result['equity_curve']
    trades = result['trades']
    closed = [trade['pnl'] for trade in trades if trade['side'] == 'SELL']
    peak = result['initial_cash']
    drawdowns = []
    for point in curve:
        peak = max(peak, point['equity'])
        drawdowns.append({
            'date': point['date'], 'phase': point['phase'],
            'drawdown': round((peak - point['equity']) / peak, 6),
        })
    returns = [(after['equity'] - before['equity']) / before['equity']
               for before, after in zip(curve, curve[1:]) if before['equity'] > 0]
    unavailable = 'no_trades' if not trades else 'no_closed_trades'
    gross_profit = sum(pnl for pnl in closed if pnl > 0)
    gross_loss = -sum(pnl for pnl in closed if pnl < 0)

    def metric(value, status='ok'):
        return {'value': round(value, 6) if value is not None else None, 'status': status}

    if len(returns) < 2:
        sharpe = metric(None, 'insufficient_sample')
    elif not trades:
        sharpe = metric(None, 'no_trades')
    elif pstdev(returns) == 0:
        sharpe = metric(None, 'zero_variance')
    else:
        sharpe = metric(mean(returns) / pstdev(returns) * sqrt(252))
    fees = round(sum(trade['fee'] for trade in trades), 2)
    taxes = round(sum(trade['tax'] for trade in trades), 2)
    return {
        'version': 1,
        'definitions': {
            'total_return': '期末淨值 / 起始本金 − 1；包含已實現及未實現損益，已扣實際發生成本。',
            'max_drawdown': '起始本金納入峰值；逐日 (歷史峰值 − 淨值) / 歷史峰值的最大值。',
            'win_rate': '扣除買賣成本後損益大於零的已平倉交易數 / 已平倉交易數；損益兩平也計入分母。',
            'profit_factor': '已平倉正損益總和 / 已平倉負損益絕對值總和；無虧損時不填零或無限大。',
            'sharpe_ratio': '逐交易日淨值簡單報酬平均 / 母體標準差 × √252；無風險報酬設為 0，含起始本金到首日收盤，至少 2 個有效日報酬。',
        },
        'metrics': {
            'total_return': metric((result['final_equity'] - result['initial_cash']) / result['initial_cash']),
            'max_drawdown': metric(max(point['drawdown'] for point in drawdowns)),
            'win_rate': metric(sum(pnl > 0 for pnl in closed) / len(closed)) if closed else metric(None, unavailable),
            'profit_factor': metric(gross_profit / gross_loss) if gross_loss > 0 else metric(None, 'no_losses' if closed else unavailable),
            'sharpe_ratio': sharpe,
        },
        'return_sample_count': len(returns),
        'drawdown_curve': drawdowns,
        'costs': {'fees': fees, 'taxes': taxes, 'total': round(fees + taxes, 2)},
        'realized_pnl': result['realized_pnl'],
        'unrealized_pnl': round(sum(position['unrealized_pnl'] for position in result['open_positions']), 2),
        'closed_trade_count': len(closed),
        'open_positions': result['open_positions'],
        'notes': [
            '未實現損益為期末市值減含買入費用的成本，不預扣未來賣出費稅；交易成本已計入損益，勿重複扣除。',
            'Sharpe 的最低樣本門檻只表示公式可計算，不代表統計可靠；估值與缺價限制沿用該次成交政策。',
        ],
    }
