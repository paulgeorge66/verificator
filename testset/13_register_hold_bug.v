module gated_reg (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire [7:0] d,
    output reg  [7:0] q
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            q <= 8'h00;
        end else if (en) begin
            q <= d;
        end else begin
            q <= q + 8'h01;
        end
    end
endmodule
