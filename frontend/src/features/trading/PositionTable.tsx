import type { Position } from '../../api/contracts'
import { clsx, formatCurrency, formatNumber } from '../../shared/format'
import { HoldingAssessment } from './HoldingAssessment'

type PositionTableProps = {
  positions: Position[]
  portfolio?: boolean
}

export function PositionTable({ positions, portfolio }: PositionTableProps) {
  if (positions.length === 0) {
    if (portfolio) return <div className="empty-card">目前沒有模擬持倉。展開下方「資金與持倉設定」即可新增。</div>
    return <div className="empty-card">目前沒有持倉，先到初始化頁輸入部位，或在工作台直接買進。</div>
  }

  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>代碼</th>
            <th>股票</th>
            <th>數量</th>
            <th>均價</th>
            <th>市價</th>
            <th>未實現損益</th>
            <th>最近持倉評估</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((position) => (
            <tr key={position.stock_code}>
              <td>{position.stock_code}</td>
              <td>{position.stock_name}</td>
              <td>{formatNumber(position.quantity)}</td>
              <td>{formatCurrency(position.avg_cost)}</td>
              <td>{formatCurrency(position.market_price)}</td>
              <td className={clsx(position.unrealized_pnl >= 0 ? 'positive' : 'negative')}>
                {formatCurrency(position.unrealized_pnl)}
              </td>
              <td><HoldingAssessment assessment={position.last_assessment} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
