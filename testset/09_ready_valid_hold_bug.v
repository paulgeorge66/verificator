module stream_loader (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ready,
    output reg        valid,
    output reg [7:0]  data
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid <= 1'b0;
            data  <= 8'h00;
        end else if (ready) begin
            valid <= 1'b0;
            data  <= data + 8'h01;
        end else begin
            valid <= 1'b1;
            data  <= data + 8'h01;
        end
    end
endmodule
