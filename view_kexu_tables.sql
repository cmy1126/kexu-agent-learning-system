USE kexu;

SELECT
  id AS '资料编号',
  name AS '资料名称',
  material_type AS '资料类型',
  status AS '状态',
  user_id AS '用户编号',
  created_at AS '创建时间'
FROM materials
ORDER BY id;
