(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (memory $m 1)
  (func (export "f") (param i32) (result i32)
    (i32.load $m (local.get 0))))
