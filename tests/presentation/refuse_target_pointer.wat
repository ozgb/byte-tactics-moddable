(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (import "display" "Target" (func $Target (param i32)))
  (func (export "Load") (param i32) (result i32) (i32.const 0))
  (func (export "Shutdown"))
  (func (export "Frame") (param i32) (result i32)
    (call $Target (i32.const -268435456))
    (i32.const 0)))
