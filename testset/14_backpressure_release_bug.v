module stall_bridge (
    input  wire clk,
    input  wire rst_n,
    input  wire req,
    input  wire ready,
    output reg  stall
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stall <= 1'b0;
        end else if (req && !ready) begin
            stall <= 1'b1;
        end else if (ready) begin
            stall <= 1'b1;
        end
    end
endmodule
