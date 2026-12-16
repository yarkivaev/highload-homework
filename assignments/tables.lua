-- Separate table rows without changing line spacing inside cells.
function Table(tbl)
  if FORMAT ~= 'latex' then return end
  for _, row in ipairs(tbl.head.rows) do
    for _, cell in ipairs(row.cells) do
      local block = cell.contents[1]
      if block then block.content = {pandoc.Strong(block.content)} end
    end
  end

  for _, body in ipairs(tbl.bodies) do
    for i, row in ipairs(body.body) do
      if i > 1 then
        local first = row.cells[1].contents[1]
        first.content:insert(1, pandoc.RawInline('latex', '\\specialrule{0.18pt}{3pt}{3pt}'))
      end
    end
  end
  return tbl
end
