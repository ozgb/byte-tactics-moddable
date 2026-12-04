(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (import "weapons" "FindWeaponByName" (func $FindWeaponByName (param i32) (result i32)))
  (data (i32.const 688128) "a refused import ran\00")
  (func $start
    (drop (call $FindWeaponByName (i32.const 688128))))
  (start $start)
  (func (export "Load") (param i32) (result i32) (i32.const 0))
  (func (export "Shutdown"))
  (func (export "Frame") (param i32) (result i32) (i32.const 1)))
