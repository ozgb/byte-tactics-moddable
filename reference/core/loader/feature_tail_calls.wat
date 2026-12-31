(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func $b (param i32) (result i32)
    (local.get 0))
  (func (export "f") (param i32) (result i32)
    (return_call $b (local.get 0))))
