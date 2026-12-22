(module
  (import "calc_host" "Neg" (func $neg (param i32) (result i32)))
  (func (export "Twice") (param v128) (result v128)
    local.get 0 local.get 0 i32x4.add local.get 0 f64x2.mul))
