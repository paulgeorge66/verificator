module simple_gate (
    input a,
    input b,
    output y
);
    assign y = a & b // Error: Missing semicolon
endmodule
