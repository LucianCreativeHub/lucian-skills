# 参数与行为

脚本语法为 ID [业务短语] [--range 1-3,7] [--budget 8000] [--review] [--followups] [--inspect | --stats | --chain] [--page 1]。业务短语作为单个参数按字面匹配，星号为命中轮次，无星号的邻近轮可能无关。--range 先限制轮次。不要擅自放宽筛选。
--followups 只选有多条用户消息的轮次，再按范围和业务筛选，不与 --chain 组合。目录 (+N) 为追加条数，统计 followup_turns 和 followups 为选中范围内多输入轮数和追加条数。
--inspect 仅展示精简目录，--page 从 1 开始。--stats 只汇报统计，input 和 cached 是日志最后记录的累计量，非单轮费用。--review 和“只恢复”均只汇报。
--chain 必须明确要求，沿首条用户消息中的独立交接命令最多回溯三次，不与业务或范围组合。检查各来源是否同一任务。
预算为 512 至 32000。utf8-upper 表示按 UTF-8 字节保守裁剪。不要为凑满预算继续调用。
