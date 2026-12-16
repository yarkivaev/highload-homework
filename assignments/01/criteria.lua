-- Separate acceptance scenarios without changing line spacing inside cells.
function Table(tbl)
  if FORMAT ~= 'latex' then return end
  local header = tbl.head.rows[1]
  if not header or pandoc.utils.stringify(header.cells[1].contents) ~= 'Сценарий' then
    return
  end

  for _, cell in ipairs(header.cells) do
    local block = cell.contents[1]
    block.content = {pandoc.Strong(block.content)}
  end
  for i, row in ipairs(tbl.bodies[1].body) do
    if i > 1 then
      -- The separator belongs between rows, before the first cell starts.
      local first = row.cells[1].contents[1]
      first.content:insert(1, pandoc.RawInline('latex', '\\specialrule{0.18pt}{4pt}{4pt}'))
    end
  end
  return tbl
end
