(module
  (import "calc_host" "Neg" (func $neg (param i32) (result i32)))
  (func (export "Half") (param f32) (result f32) (local f32)
    local.get 0 f32.const 0.5 f32.mul
    local.tee 1 f32.const nan local.get 1 local.get 1 f32.eq select)
  (func (export "Root") (param f64) (result f64) (local f64)
    local.get 0 f64.sqrt
    local.tee 1 f64.const nan local.get 1 local.get 1 f64.eq select))
