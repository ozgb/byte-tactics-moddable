(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func $start
    f32.const 1
    f32.const 0
    f32.div
    drop
    unreachable)
  (start $start))
