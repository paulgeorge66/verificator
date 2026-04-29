module accumulator (
    input clk,
    input [7:0] data_in,
    output [7:0] data_out
);
    reg [7:0] sum;
    always @(posedge clk) begin
        sum = sum + data_in; // Error: Blocking assignment in sequential logic
    end
    assign data_out = sum;
endmodule
