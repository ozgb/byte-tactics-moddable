(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func $pair (result i32 i32)
    (i32.const 3) (i32.const 4))
  (func (export "f") (param i32) (result i32)
    (call $pair) (i32.add)))
