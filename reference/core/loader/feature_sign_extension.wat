(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "f") (param i32) (result i32)
    (i32.extend8_s (local.get 0))))
